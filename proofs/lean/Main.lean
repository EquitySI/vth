import Exec.Model
import Lean.Data.Json
/-! Answers shared cases with the model, in the form of `tests/logic/exec_adapter.py`: one JSON object per line. -/
open Lean Exec

abbrev Read := Except String

def int (j : Json) (name : String) : Read Int := do (← j.getObjVal? name).getInt?
def text (j : Json) (name : String) : Read String := do (← j.getObjVal? name).getStr?
def list (j : Json) (name : String) : Read (List Json) := do return (← (← j.getObjVal? name).getArr?).toList
def maybe (j : Json) : Read (Option Int) := if j.isNull then pure none else some <$> j.getInt?

def readSide (j : Json) : Read Side := do
  match ← text j "side" with
  | "BUY" => pure .buy
  | "SELL" => pure .sell
  | other => throw s!"no side {other}"

def readRule : String → Read PriceRule
  | "market" => pure .market
  | "limit" => pure .limit
  | "touch-join" => pure .touchJoin
  | "touch-take" => pure .touchTake
  | "touch-clamped" => pure .touchClamped
  | other => throw s!"no price rule {other}"

def readSlice (j : Json) : Read Slice := do
  match (← j.getArr?).toList with
  | [index, due, qty, rule, price] =>
    return ⟨← index.getInt?, ← due.getInt?, ← qty.getInt?, ← readRule (← rule.getStr?), ← maybe price⟩
  | _ => throw "a slice has five values"

def readChild (j : Json) : Read Child := do
  match (← j.getArr?).toList with
  | [index, qty, price, type] =>
    let type ← match ← type.getStr? with
      | "MARKET" => pure OrderType.market
      | "LIMIT" => pure OrderType.limit
      | other => throw s!"no order type {other}"
    return ⟨← index.getInt?, ← qty.getInt?, ← maybe price, type⟩
  | _ => throw "a child has four values"

def readDesk (j : Json) : Read Desk := do
  return ⟨← readSide j, ← maybe (← j.getObjVal? "limit"), ← (← list j "slices").mapM readSlice, (← int j "next").toNat⟩

def readPlan (j : Json) : Read PlanCase := do
  return ⟨← int j "step", ← int j "qty", ← int j "start", ← int j "stop", ← (← list j "slices").mapM readSlice⟩

def readReply (j : Json) (name : String) : Read Reply := do
  match ← text j name with
  | "returned" => pure .returned
  | "raised" => pure .raised
  | "EXEC_PARAM" => pure (.refused .param)
  | "EXEC_PLUGIN" => pure (.refused .plugin)
  | "EXEC_SLICE_TOO_SMALL" => pure (.refused .sliceTooSmall)
  | _ => pure (.refused .other)

def readDecided (j : Json) : Read Decided := do
  match ← text j "decided" with
  | "send" => .send <$> readChild (← j.getObjVal? "child")
  | "wait" => .wait <$> int j "until"
  | "finish" => pure .finish
  | "refuse" => pure .refuse
  | _ => pure .nothing

def codeText : Code → String
  | .param => "EXEC_PARAM"
  | .plugin => "EXEC_PLUGIN"
  | .sliceTooSmall => "EXEC_SLICE_TOO_SMALL"
  | .other => "other"

def whyText : Why → String
  | .noSlice => "no slice"
  | .total => "total"
  | .index => "index"
  | .due => "due"
  | .sliceQty => "slice qty"
  | .stepSize => "step_size"
  | .qty => "qty"
  | .tickSize => "tick_size"
  | .limitPrice => "limit_price"
  | .interval => "interval"

def said (outcome : String) (more : List (String × Json) := []) : Json := Json.mkObj (("outcome", .str outcome) :: more)

def sliceJson (s : Slice) : Json :=
  let rule := if s.rule = .limit then "limit" else "market"
  .arr #[toJson s.index, toJson s.due, toJson s.qty, .str rule, match s.price with | none => .null | some p => toJson p]

def answer (j : Json) : Read Json := do
  match ← text j "kind" with
  | "child" => return match checkChild (← readDesk j) (← readChild (← j.getObjVal? "child")) with
    | .sent => said "child sent"
    | .extraSlice => said "child extra slice"
    | .planDeviation => said "child plan deviation"
    | .priceRule => said "child price rule"
  | "plan" => return match runPlan (← readPlan j) with
    | .accepted => said "plan accepted"
    | .refused code why => said "plan refused" [("code", .str (codeText code)), ("why", .str (whyText why))]
  | "workable" =>
    let n ← int j "n"
    let c : WorkCase := ⟨← int j "qty", ← int j "step", ← int j "min_qty", ← int j "min_notional",
      ← maybe (← j.getObjVal? "price"), n⟩
    let w := largestWorkableN c
    return said (if w ≤ 0 then "workable none" else if w = n then "workable all" else "workable fewer") [("n", toJson w)]
  | "twap" =>
    let c : TwapCase := ⟨← int j "qty", ← int j "step", ← int j "min_qty", ← int j "min_notional", ← int j "tick",
      ← maybe (← j.getObjVal? "limit"), ← int j "start", ← int j "stop", ← int j "interval"⟩
    return match twap c with
    | .planned slices => said "twap planned" [("slices", .arr (slices.map sliceJson).toArray)]
    | .refused why => said "twap refused" [("why", .str (whyText why))]
    | .tooSmall n => said "twap too small" [("n", toJson n)]
  | "judge-plan" =>
    let kept := judgePlan ⟨← readPlan j, ← readReply j "validate", ← readReply j "plan"⟩
    return said (if kept then "plan rule kept" else "plan rule broken")
  | "judge-decision" =>
    let kept := judgeDecision ⟨← readDesk j, ← int j "at", ← readDecided j⟩
    return said (if kept then "decision rule kept" else "decision rule broken")
  | other => throw s!"no kind {other}"

partial def answerAll (input output : IO.FS.Stream) : IO Unit := do
  let line ← input.getLine
  if line.isEmpty then return
  match Json.parse line >>= answer with
  | .error problem => throw (IO.userError s!"{problem} in {line}")
  | .ok got => output.putStrLn got.compress
  answerAll input output

def main : IO Unit := do answerAll (← IO.getStdin) (← IO.getStdout)
