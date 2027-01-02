import Caps.Model
import Exec.Model
import Limit.Model
import Profile.Model
import Lean.Data.Json
/-! Answers shared cases with the models, in the form of `tests/logic/exec_adapter.py`, `caps_cases.py`,
`limit_cases.py` and `profile_cases.py`: one JSON object per line. -/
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

def readTouch (j : Json) : Read (Option Caps.Touch) := do
  if j.isNull then return none
  match (← j.getArr?).toList with
  | [named, bid, ask, time] => return some ⟨← named.getBool?, ← bid.getInt?, ← ask.getInt?, ← time.getInt?⟩
  | _ => throw "a touch has four values"

def readSend (j : Json) : Read Caps.Send := do
  match (← j.getArr?).toList with
  | [time, value] => return ⟨← time.getInt?, ← maybe value⟩
  | _ => throw "a send has two values"

def readCaps (j : Json) : Read Caps.Case := do
  let side ← match ← readSide j with
    | .buy => pure Caps.Side.buy
    | .sell => pure Caps.Side.sell
  let type ← match ← text j "type" with
    | "MARKET" => pure Caps.OrderType.market
    | "LIMIT" => pure Caps.OrderType.limit
    | other => throw s!"no order type {other}"
  let opt (name : String) : Read (Option Int) := do maybe (← j.getObjVal? name)
  return ⟨side, type, ← int j "qty", ← opt "limit", ← opt "reference", ← readTouch (← j.getObjVal? "touch"),
    ← int j "now", ← int j "max_order", ← opt "max_count", ← opt "max_day", ← (← list j "sends").mapM readSend,
    ← (← j.getObjVal? "again").getBool?, ← (← j.getObjVal? "live").getBool?, ← (← j.getObjVal? "gap").getBool?⟩

def readRun (j : Json) : Read Caps.RunCase := do
  return ⟨← readCaps j, ← int j "own", ← int j "step", ← readTouch (← j.getObjVal? "next")⟩

def readTight (j : Json) : Read Caps.TightCase := do
  return ⟨← readCaps j, ← maybe (← j.getObjVal? "own"), ← maybe (← j.getObjVal? "age")⟩

def capsText : Caps.Why → String
  | .missing => "touch missing"
  | .symbol => "touch symbol"
  | .inverted => "touch inverted"
  | .stale => "touch stale"
  | .noMarketData => "touch no_market_data"
  | .inexact => "inexact"
  | .constraints => "constraints"
  | .orderValue => "max_order_value"
  | .ordersPerDay => "max_orders_per_day"
  | .noValue => "no value"
  | .notionalPerDay => "max_notional_per_day"

def readLimit (j : Json) : Read Limit.Case := do
  let side ← match ← readSide j with
    | .buy => pure Limit.Side.buy
    | .sell => pure Limit.Side.sell
  return ⟨side, ← int j "qty", ← int j "close", ← int j "tick", ← int j "lot", ← int j "most"⟩

def limitText : Limit.Why → String
  | .qty => "qty"
  | .limitPrice => "limit_price"
  | .maxOrderValue => "max_order_value"

def readPair (j : Json) : Read (Int × Int) := do
  match (← j.getArr?).toList with
  | [first, second] => return (← first.getInt?, ← second.getInt?)
  | _ => throw "a pair has two values"

def readOrder (j : Json) : Read Profile.Order := do
  match (← j.getArr?).toList with
  | [qty, filled, fills, state, price] =>
    let settled := (← state.getStr?) == "settled"
    return ⟨← qty.getInt?, ← filled.getInt?, ← (← fills.getArr?).toList.mapM readPair, settled, ← maybe price⟩
  | _ => throw "an order has five values"

def readVolume (j : Json) : Read (Option Profile.Volume) := do
  if j.isNull then return none
  match (← j.getArr?).toList with
  | [share, over, bars] => return some ⟨← share.getInt?, ← over.getInt?, ← (← bars.getArr?).toList.mapM readPair⟩
  | _ => throw "a volume has three values"

def readProfile (j : Json) : Read Profile.Case := do
  let limit ← int j "limit"
  let price ← match ← readSide j with
    | .buy => pure limit
    | .sell => pure (max limit (← int j "bid"))
  let most ← int j "most"
  return ⟨← int j "now", ← int j "start", ← int j "pace", ← int j "qty", ← int j "step", price, ← int j "scale",
    ← int j "share", ← maybe (← j.getObjVal? "value"), ← readVolume (← j.getObjVal? "volume"), ← int j "least",
    if most = 0 then none else some most, ← (← list j "orders").mapM readOrder⟩

def profileText : Profile.Why → String
  | .order => "order"
  | .slice => "slice"
  | .volume => "volume"
  | .venue => "venue"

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
  | "caps" => return match Caps.submit (← readCaps j) with
    | .sent value => said "sent" [("value", toJson value)]
    | .held => said "held"
    | .refused why => said (capsText why)
  | "run_cap" =>
    let r ← readRun j
    return match Caps.handOver r with
    | .sent qty value =>
      said (if qty = r.order.qty then "sent whole" else "sent cut") [("qty", toJson qty), ("value", toJson value)]
    | .held => said "held"
    | .rejected => said "rejected"
    | .refused why => said (capsText why)
  | "tight" => return match Caps.submitWith (← readTight j) with
    | .over _ => said "above the cap of the caller"
    | .ended (.sent value) => said "sent" [("value", toJson value)]
    | .ended .held => said "held"
    | .ended (.refused why) => said (capsText why)
  | "limit" => return match Limit.atTheClose (← readLimit j) with
    | .sent price => said "at the close" [("price", toJson price)]
    | .rejected why => said (limitText why)
  | "profile_rules" =>
    let got := Profile.largest (← readProfile j)
    let some_ := if got.1 = 0 then "none" else "some"
    return said s!"{some_} by {profileText got.2}" [("qty", toJson got.1)]
  | "profile_due" =>
    let r : Profile.Run := ⟨← (← list j "pieces").mapM readPair, ← int j "pace", ← int j "slices", ← int j "qty", ← int j "step"⟩
    let now ← int j "now"
    let k := Profile.sliceAt r now
    return said (if k = r.slices then "due whole" else "due in part")
      [("elapsed", toJson (Profile.elapsed r now)), ("slice", toJson k), ("due", toJson (Profile.due r now))]
  | other => throw s!"no kind {other}"

partial def answerAll (input output : IO.FS.Stream) : IO Unit := do
  let line ← input.getLine
  if line.isEmpty then return
  match Json.parse line >>= answer with
  | .error problem => throw (IO.userError s!"{problem} in {line}")
  | .ok got => output.putStrLn got.compress
  answerAll input output

def main : IO Unit := do answerAll (← IO.getStdin) (← IO.getStdout)
