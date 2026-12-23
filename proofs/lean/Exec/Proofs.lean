import Exec.Spec
/-! Proofs of `Spec.lean`: per rule one theorem that it always holds (or that it does not), and one that some input reaches
it. A rule the code breaks today (#1140) is refuted here with the case that was run on the real code. -/
namespace Exec

/-! ## The child of a slice -/

theorem not_worse (side : Side) (limit : Option Int) (p : Int) :
    worse side limit p = false ↔
      ∀ l : Int, limit = some l → (side = .buy → p ≤ l) ∧ (side = .sell → l ≤ p) := by
  cases limit <;> cases side <;> simp [worse]

theorem sent_iff (d : Desk) (child : Child) (made : child.type = .market ↔ child.price = none) :
    checkChild d child = .sent ↔ NextSlice d child := by
  unfold checkChild NextSlice
  cases found : d.slices[d.next]? with
  | none => simp
  | some s =>
    simp only [Option.some.injEq, exists_eq_left']
    by_cases here : child.index ≠ d.next ∨ child.qty ≠ s.qty
    · simp only [here, ite_true]
      constructor
      · intro h; cases h
      · rintro ⟨a, b, _⟩; rcases here with h | h <;> contradiction
    · have same : child.index = d.next ∧ child.qty = s.qty := by
        constructor <;> (apply Classical.byContradiction; intro h; exact here (by simp [h]))
      simp only [same, true_and]
      cases kind : child.type <;> cases price : child.price <;> simp only [kind, price] at made ⊢
      · by_cases m : s.rule = .market <;> simp [m]
      · simp at made
      · simp at made
      · rename_i p
        by_cases m : s.rule = .market
        · simp [m]
        · have limit := not_worse d.side d.limit p
          cases planned : s.price with
          | none => cases w : worse d.side d.limit p <;> simp [m, w, ← limit]
          | some q =>
            by_cases e : q = p
            · subst e; cases w : worse d.side d.limit q <;> simp [m, w, ← limit]
            · have e' : ¬ p = q := fun h => e h.symm
              simp [m, e, e']

theorem exe_r3 : EXE_R3.Always := fun c made => sent_iff c.desk c.child made
theorem exe_r3_reached : EXE_R3.Reached :=
  ⟨⟨⟨.buy, none, [], 0⟩, ⟨0, 1, none, .market⟩⟩, by simp [EXE_R3]⟩

/-! ## The plan of a parent -/

theorem slices_ok (start stop : Int) (slices : List Slice) : ∀ first : Int,
    checkSlices start stop first slices = none ↔
      ∀ (i : Nat) (s : Slice), slices[i]? = some s → s.index = first + i ∧ start ≤ s.due ∧ s.due < stop ∧ 0 < s.qty := by
  induction slices with
  | nil => intro first; simp [checkSlices]
  | cons s rest keeps =>
    intro first
    unfold checkSlices
    constructor
    · intro ok i x at_i
      split at ok; · cases ok
      split at ok; · cases ok
      split at ok; · cases ok
      cases i with
      | zero => simp at at_i; subst at_i; simp; omega
      | succ i =>
        have := (keeps (first + 1)).mp ok i x (by simpa using at_i)
        push_cast; omega
    · intro all
      have here := all 0 s (by simp)
      simp at here
      rw [ite_eq_right (by omega), ite_eq_right (by omega), ite_eq_right (by omega)]
      refine (keeps (first + 1)).mpr fun i x at_i => ?_
      have := all (i + 1) x (by simpa using at_i)
      push_cast at this; omega

theorem valid_iff (qty start stop : Int) (slices : List Slice) :
    validatePlan qty start stop slices = none ↔ Describes slices qty start stop := by
  unfold validatePlan Describes
  by_cases empty : slices = []
  · simp [empty]
  · by_cases sum : (slices.map (·.qty)).sum = qty
    · simp only [empty, sum, ne_eq, not_true, not_false_eq_true, ite_false, true_and]
      simpa using slices_ok start stop slices 0
    · simp [empty, sum]

theorem on_step {qty step : Int} : OnStep qty step ↔ qty % step = 0 := by
  constructor
  · rintro ⟨lots, rfl⟩; exact Int.mul_emod_left lots step
  · intro h; exact ⟨qty / step, (Int.ediv_mul_cancel (Int.dvd_of_emod_eq_zero h)).symm⟩

/-- 1.05 at step 0.1, planned as 0.5 + 0.55, through an algorithm that does not look at the step. -/
def offStep : PlanCase :=
  ⟨10, 105, 0, 60, [⟨0, 0, 50, .market, none⟩, ⟨1, 30, 55, .market, none⟩]⟩

theorem exe_r4 : ¬ EXE_R4.Always := by
  intro always
  have accepted : runPlan offStep = .accepted := by decide
  have off : ¬OnStep offStep.qty offStep.step := by rw [on_step]; decide
  obtain ⟨why, refused⟩ := (always offStep (by simp [EXE_R4, offStep])).1 off
  rw [accepted] at refused
  cases refused
theorem exe_r4_reached : EXE_R4.Reached := ⟨offStep, by simp [EXE_R4, offStep]⟩

/-! ## The largest workable number of slices -/

/-- The slice of `m` is a whole number of steps, and no larger one fits `m` times. -/
theorem floor_fits {qty m step : Int} (pos : 0 < m) (some' : 0 < step) :
    qty / (m * step) * step * m ≤ qty ∧ qty < (qty / (m * step) * step + step) * m := by
  have both : 0 < m * step := Int.mul_pos pos some'
  have low := Int.ediv_mul_le qty (Int.ne_of_gt both)
  have high := Int.lt_ediv_add_one_mul_self qty both
  have one : qty / (m * step) * step * m = qty / (m * step) * (m * step) := by
    rw [Int.mul_assoc, Int.mul_comm step m]
  have two : (qty / (m * step) * step + step) * m = (qty / (m * step) + 1) * (m * step) := by
    rw [Int.add_mul, Int.add_mul, one, Int.one_mul, Int.mul_comm step m]
  omega

/-- So every whole number of steps that fits `m` times is at most the slice of `m`. -/
theorem floor_largest {qty m step lots : Int} (pos : 0 < m) (some' : 0 < step) (fits : lots * step * m ≤ qty) :
    lots ≤ qty / (m * step) := by
  refine (Int.le_ediv_iff_mul_le (Int.mul_pos pos some')).mpr ?_
  rw [Int.mul_comm m step, ← Int.mul_assoc]; exact fits

/-- With a minimum quantity above 0 the test of the walk is the word "works" of the rule. -/
theorem clears_iff {c : WorkCase} (sound : Sound c) (min : 0 < c.minQty) {m : Int} (pos : 0 < m) :
    clears c m = true ↔ Works c m := by
  obtain ⟨_, step, _, notional, _, price⟩ := sound
  have fits := (floor_fits (qty := c.qty) pos step).1
  constructor
  · intro ok
    simp only [clears, floorToStep, Bool.and_eq_true] at ok
    have least := of_decide_eq_true ok.1
    refine ⟨pos, c.qty / (m * c.step), ?_, fits, least, ?_⟩
    · apply Classical.byContradiction; intro none'
      have := Int.mul_nonpos_of_nonpos_of_nonneg (a := c.qty / (m * c.step)) (b := c.step) (by omega) (by omega)
      omega
    · intro p is
      have second := ok.2
      simp only [is, Bool.or_eq_true] at second
      rcases second with free | enough
      · have free := of_decide_eq_true free
        have : 0 ≤ c.qty / (m * c.step) * c.step * p := Int.mul_nonneg (by omega) (by have := price p is; omega)
        omega
      · exact of_decide_eq_true enough
  · rintro ⟨_, lots, _, fit, least, worth⟩
    have more := floor_largest pos step fit
    have bigger : lots * c.step ≤ c.qty / (m * c.step) * c.step := Int.mul_le_mul_of_nonneg_right more (by omega)
    simp only [clears, floorToStep, Bool.and_eq_true]
    refine ⟨decide_eq_true (by omega), ?_⟩
    cases is : c.price with
    | none => rfl
    | some p =>
      simp only [Bool.or_eq_true]
      right; apply decide_eq_true
      have := worth p is
      have := Int.mul_le_mul_of_nonneg_right bigger (Int.le_of_lt (price p is))
      omega

/-- What passes the two divisions is at most the bound, and the bound passes them. -/
theorem bound_spec {c : WorkCase} (sound : Sound c) (min' : 0 < c.minQty) :
    0 ≤ bound c ∧ bound c ≤ c.n ∧ bound c * c.minQty ≤ c.qty ∧
      (∀ p : Int, c.price = some p → bound c * c.minNotional ≤ c.qty * p) ∧
      ∀ m : Int, m ≤ c.n → m * c.minQty ≤ c.qty → (∀ p : Int, c.price = some p → m * c.minNotional ≤ c.qty * p) →
        m ≤ bound c := by
  obtain ⟨qty, _, _, notional, n, price⟩ := sound
  have byQty : ∀ m, m ≤ c.qty / c.minQty ↔ m * c.minQty ≤ c.qty := fun m => Int.le_ediv_iff_mul_le min'
  have q0 : 0 ≤ c.qty / c.minQty := Int.ediv_nonneg (by omega) (by omega)
  cases is : c.price with
  | none =>
    have eq : bound c = min c.n (c.qty / c.minQty) := by simp only [bound, is, gt_iff_lt, min', ite_true]; omega
    refine ⟨by omega, by omega, (byQty _).mp (by omega), by simp, ?_⟩
    intro m a b _; have := (byQty m).mpr b; omega
  | some p =>
    have pos := price p is
    have worth : 0 ≤ c.qty * p := Int.mul_nonneg (by omega) (by omega)
    by_cases free : c.minNotional = 0
    · have eq : bound c = min c.n (c.qty / c.minQty) := by
        simp only [bound, is, gt_iff_lt, min', free, ite_true, Int.lt_irrefl, false_and, ite_false]; omega
      refine ⟨by omega, by omega, (byQty _).mp (by omega), ?_, ?_⟩
      · intro x _hx; cases _hx; rw [free, Int.mul_zero]; exact worth
      · intro m a b _; have := (byQty m).mpr b; omega
    · have some' : 0 < c.minNotional := by omega
      have byWorth : ∀ m, m ≤ c.qty * p / c.minNotional ↔ m * c.minNotional ≤ c.qty * p :=
        fun m => Int.le_ediv_iff_mul_le some'
      have w0 : 0 ≤ c.qty * p / c.minNotional := Int.ediv_nonneg worth (by omega)
      have eq : bound c = min (min c.n (c.qty / c.minQty)) (c.qty * p / c.minNotional) := by
        simp only [bound, is, gt_iff_lt, min', some', pos, and_self, ite_true]; omega
      refine ⟨by omega, by omega, (byQty _).mp (by omega), ?_, ?_⟩
      · intro x _hx; cases _hx; exact (byWorth _).mp (by omega)
      · intro m a b d; have := (byQty m).mpr b; have := (byWorth m).mpr (d p rfl); omega

/-- A number of slices that works passes the two divisions. -/
theorem works_passes {c : WorkCase} (sound : Sound c) {m : Int} (works : Works c m) :
    m * c.minQty ≤ c.qty ∧ ∀ p : Int, c.price = some p → m * c.minNotional ≤ c.qty * p := by
  obtain ⟨_, _, _, _, _, price⟩ := sound
  obtain ⟨pos, lots, _, fit, least, worth⟩ := works
  constructor
  · have := Int.mul_le_mul_of_nonneg_right least (Int.le_of_lt pos)
    rw [Int.mul_comm m]; omega
  · intro p is
    have a := Int.mul_le_mul_of_nonneg_right (worth p is) (Int.le_of_lt pos)
    have b := Int.mul_le_mul_of_nonneg_right fit (Int.le_of_lt (price p is))
    have same : lots * c.step * p * m = lots * c.step * m * p := by
      rw [Int.mul_assoc, Int.mul_comm p m, ← Int.mul_assoc]
    rw [Int.mul_comm m]; omega

/-- There is a largest workable number of slices below any candidate above which nothing works. -/
theorem largest_exists {c : WorkCase} (n0 : 0 ≤ c.n) : ∀ (k : Nat), (k : Int) ≤ c.n →
    (∀ m : Int, m ≤ c.n → Works c m → m ≤ k) → ∃ w, Largest c w := by
  intro k
  induction k with
  | zero => intro _ top; exact ⟨0, by omega, n0, .inl rfl, top⟩
  | succ k down =>
    intro small top
    by_cases works : Works c ((k + 1 : Nat) : Int)
    · exact ⟨_, by omega, small, .inr works, top⟩
    · refine down (by omega) fun m a b => ?_
      have := top m a b
      by_cases e : m = ((k + 1 : Nat) : Int)
      · subst e; exact absurd b works
      · omega

/-- The walk from `m` ends at the largest workable number `w` when `w` is at most `steps` below. -/
theorem walk_ends {c : WorkCase} (sound : Sound c) (min : 0 < c.minQty) {w : Int} (largest : Largest c w) :
    ∀ (steps : Nat) (m : Int), w ≤ m → m ≤ w + steps → m ≤ c.n → walk c steps m = w := by
  obtain ⟨w0, _, is, top⟩ := largest
  intro steps
  induction steps with
  | zero => intro m a b _; simp only [walk]; omega
  | succ steps down =>
    intro m a b small
    unfold walk
    by_cases none' : m ≤ 0
    · rw [ite_eq_left none']; omega
    · rw [ite_eq_right none']
      by_cases ok : clears c m = true
      · rw [ite_eq_left ok]
        have := top m small ((clears_iff sound min (by omega)).mp ok); omega
      · rw [ite_eq_right ok]
        have : w ≠ m := by
          intro e; subst e
          rcases is with zero | works
          · omega
          · exact ok ((clears_iff sound min (by omega)).mpr works)
        refine down (m - 1) (by omega) ?_ (by omega)
        push_cast at b; omega

theorem exe_r8 : EXE_R8.Always := by
  rintro c ⟨sound, short, min⟩
  obtain ⟨b0, bn, bq, bp, btop⟩ := bound_spec sound min
  obtain ⟨w, largest⟩ := largest_exists (c := c) (by omega) c.n.toNat (by omega) (by intro m a _; omega)
  have low : w ≤ bound c := by
    rcases largest.2.2.1 with zero | works
    · omega
    · have := works_passes sound works; exact btop w largest.2.1 this.1 this.2
  have high := short w (bound c) largest bn bq bp
  have ends := walk_ends sound min largest 1024 (bound c) low (by omega) bn
  show Largest c (largestWorkableN c)
  rw [largestWorkableN, ends]; exact largest

/-- Quantity 3000, step 1, minimum 1.5, 2000 slices: 1500. -/
theorem exe_r8_reached : EXE_R8.Reached := by
  refine ⟨⟨300, 10, 15, 0, none, 20⟩, by simp [Sound], ?_, by decide⟩
  intro w m largest small _ _
  have := largest.1
  simp only at small; omega

/-- Quantity 30000, step 1, minimum 1.5, 20000 slices: the code names 18976, where a slice is 1. -/
def longWalk : WorkCase := ⟨300000, 10, 15, 0, none, 20000⟩

theorem exe_r5 : ¬ EXE_R5.Always := by
  intro always
  have named : largestWorkableN longWalk = 18976 := by decide +kernel
  have largest := always longWalk (by simp [EXE_R5, Sound, longWalk])
  simp only [EXE_R5, named] at largest
  rcases largest.2.2.1 with zero | ⟨_, lots, _, fit, least, _⟩
  · omega
  · simp only [longWalk] at fit least; omega
theorem exe_r5_reached : EXE_R5.Reached := ⟨longWalk, by simp [EXE_R5, Sound, longWalk]⟩

/-- Quantity 2, step 1, minimum 0, 3 slices: the code names 3, where a slice is 0. -/
def zeroSlice : WorkCase := ⟨2, 1, 0, 0, none, 3⟩

theorem zeroSlice_short : Sound zeroSlice ∧ ShortWalk zeroSlice := by
  refine ⟨by simp [Sound, zeroSlice], fun w m largest small _ _ => ?_⟩
  have := largest.1
  simp only [zeroSlice] at small; omega

theorem exe_r7 : ¬ EXE_R7.Always := by
  intro always
  have named : largestWorkableN zeroSlice = 3 := by decide +kernel
  have largest := always zeroSlice zeroSlice_short
  simp only [EXE_R7, named] at largest
  rcases largest.2.2.1 with zero | ⟨_, lots, _, fit, _, _⟩
  · omega
  · simp only [zeroSlice] at fit; omega
theorem exe_r7_reached : EXE_R7.Reached := ⟨zeroSlice, zeroSlice_short⟩

/-! ## The plan of `twap` -/

/-- What the loop writes at place `i`. -/
theorem sliced (c : TwapCase) (each : Int) : ∀ (left : Nat) (first given : Int) (i : Nat) (s : Slice),
    (sliceUp c each left first given)[i]? = some s →
      i < left ∧ s.index = first + i ∧ s.due = c.start + c.interval * (first + i) ∧
      s.qty = if i + 1 = left then c.qty - (given + each * i) else each := by
  intro left
  induction left with
  | zero => intro _ _ i s h; simp [sliceUp] at h
  | succ left keeps =>
    intro first given i s h
    unfold sliceUp at h
    cases i with
    | zero =>
      simp only [List.getElem?_cons_zero, Option.some.injEq] at h
      subst h
      by_cases last : left = 0 <;> simp [last]
    | succ i =>
      simp only [List.getElem?_cons_succ] at h
      have more : left ≠ 0 := by intro e; subst e; simp [sliceUp] at h
      rw [ite_eq_right more] at h
      obtain ⟨a, b, d, e⟩ := keeps (first + 1) (given + each) i s h
      have place : first + 1 + (i : Int) = first + ((i + 1 : Nat) : Int) := by push_cast; omega
      refine ⟨by omega, by omega, by rw [d, place], ?_⟩
      rw [e]
      by_cases last : i + 1 = left
      · have : i + 1 + 1 = left + 1 := by omega
        rw [ite_eq_left last, ite_eq_left this]; push_cast; rw [Int.mul_add]; omega
      · have : ¬ i + 1 + 1 = left + 1 := by omega
        rw [ite_eq_right last, ite_eq_right this]

theorem sliced_length (c : TwapCase) (each : Int) : ∀ (left : Nat) (first given : Int),
    (sliceUp c each left first given).length = left := by
  intro left
  induction left with
  | zero => intros; rfl
  | succ left keeps => intros; simp [sliceUp, keeps]

theorem sliced_sum (c : TwapCase) (each : Int) : ∀ (left : Nat) (first given : Int), left ≠ 0 →
    ((sliceUp c each left first given).map (·.qty)).sum = c.qty - given := by
  intro left
  induction left with
  | zero => intro _ _ h; exact absurd rfl h
  | succ left keeps =>
    intro first given _
    unfold sliceUp
    by_cases last : left = 0
    · subst last; simp [sliceUp]
    · simp only [last, ite_false, List.map_cons, List.sum_cons, keeps _ _ last]; omega

/-- The three facts about the number of slices and the slice, as `twap` calculates them. -/
theorem twap_numbers {c : TwapCase} (step : 0 < c.step) (interval : 0 < c.interval)
    (some' : ¬ (c.stop - c.start) / c.interval < 1) :
    let n := (c.stop - c.start) / c.interval
    let each := floorToStep c.qty n c.step
    n * c.interval ≤ c.stop - c.start ∧ c.stop - c.start < (n + 1) * c.interval ∧
      OnStep each c.step ∧ each * n ≤ c.qty ∧ c.qty < (each + c.step) * n := by
  intro n each
  have pos : 0 < n := by omega
  have fits := floor_fits (qty := c.qty) pos step
  exact ⟨Int.ediv_mul_le _ (by omega), Int.lt_ediv_add_one_mul_self _ interval, ⟨_, rfl⟩, fits.1, fits.2⟩

/-- `validate_plan` accepts what the loop of `standard_slices` writes. -/
theorem twap_describes {c : TwapCase} (step : 0 < c.step) (interval : 0 < c.interval)
    (some' : ¬ (c.stop - c.start) / c.interval < 1)
    (each0 : 0 < floorToStep c.qty ((c.stop - c.start) / c.interval) c.step) :
    Describes (sliceUp c (floorToStep c.qty ((c.stop - c.start) / c.interval) c.step)
      ((c.stop - c.start) / c.interval).toNat 0 0) c.qty c.start c.stop := by
  obtain ⟨low, _, _, fits, _⟩ := twap_numbers (c := c) step interval some'
  generalize (c.stop - c.start) / c.interval = n at *
  generalize floorToStep c.qty n c.step = each at *
  have length := sliced_length c each n.toNat 0 0
  refine ⟨?_, by rw [sliced_sum c each n.toNat 0 0 (by omega)]; omega, fun i s h => ?_⟩
  · intro e; rw [e] at length; simp at length; omega
  · obtain ⟨before, index, due, qty⟩ := sliced c each _ 0 0 i s h
    have i1 : (i : Int) + 1 ≤ n := by omega
    have t0 : 0 ≤ c.interval * (i : Int) := Int.mul_nonneg (by omega) (by omega)
    have t1 : c.interval * ((i : Int) + 1) ≤ n * c.interval := by
      rw [Int.mul_comm n]; exact Int.mul_le_mul_of_nonneg_left i1 (by omega)
    rw [Int.mul_add] at t1
    refine ⟨by omega, by rw [due]; simp only [Int.zero_add]; omega, by rw [due]; simp only [Int.zero_add]; omega, ?_⟩
    rw [qty]
    split
    · have : each * ((i : Int) + 1) ≤ each * n := Int.mul_le_mul_of_nonneg_left i1 (by omega)
      rw [Int.mul_add] at this; omega
    · exact each0

theorem parent_refused {c : TwapCase} (step : 0 < c.step) (off : ¬OnStep c.qty c.step) :
    checkParent c.qty c.step c.tick c.limit = some .qty := by
  have : c.qty % c.step ≠ 0 := fun h => off (on_step.mpr h)
  simp [checkParent, this, show ¬ c.step ≤ 0 by omega]

theorem parent_accepted {c : TwapCase} (step : 0 < c.step) (on : OnStep c.qty c.step)
    (limit : ∀ l : Int, c.limit = some l → 0 < c.tick ∧ OnStep l c.tick) :
    checkParent c.qty c.step c.tick c.limit = none := by
  unfold checkParent
  rw [ite_eq_right (by omega), ite_eq_right (by simpa using on_step.mp on)]
  cases is : c.limit with
  | none => rfl
  | some l =>
    obtain ⟨tick, whole⟩ := limit l is
    simp only
    rw [ite_eq_right (by omega), ite_eq_right (by simpa using on_step.mp whole)]

theorem twap_shape {c : TwapCase} {slices : List Slice} (h : twap c = .planned slices) :
    ¬ (c.stop - c.start) / c.interval < 1 ∧
      0 < floorToStep c.qty ((c.stop - c.start) / c.interval) c.step ∧
      slices = sliceUp c (floorToStep c.qty ((c.stop - c.start) / c.interval) c.step)
        ((c.stop - c.start) / c.interval).toNat 0 0 := by
  unfold twap at h
  split at h; · cases h
  simp only at h
  split at h; · cases h
  split at h; · cases h
  split at h
  · cases h; exact ⟨by assumption, by omega, rfl⟩
  · cases h

theorem exe_r6 : EXE_R6.Always := by
  rintro c ⟨step, _, interval, _⟩
  refine ⟨fun off => ⟨.qty, by simp only [twap, parent_refused step off]⟩, fun slices h => ?_, ?_⟩
  · obtain ⟨some', each0, rfl⟩ := twap_shape h
    refine ⟨twap_describes step interval some' each0, _, _, ?_, (twap_numbers step interval some').1,
      (twap_numbers step interval some').2.1, (twap_numbers step interval some').2.2.1,
      (twap_numbers step interval some').2.2.2.1, (twap_numbers step interval some').2.2.2.2, fun i s at_i => ?_⟩
    · rw [sliced_length]; omega
    · obtain ⟨before, _, due, qty⟩ := sliced c _ _ 0 0 i s at_i
      refine ⟨by simpa using due, ?_⟩
      rw [qty]
      generalize (c.stop - c.start) / c.interval = n at *
      by_cases last : i + 1 = n.toNat
      · have e : (i : Int) = n - 1 := by omega
        rw [ite_eq_left last, ite_eq_left (by omega), e]; omega
      · rw [ite_eq_right last, ite_eq_right (by omega)]
  · intro n lots on limit one low high some' fit least
    have eq : (c.stop - c.start) / c.interval = n := by
      have a := (Int.le_ediv_iff_mul_le interval).mpr low
      have b := (Int.ediv_lt_iff_lt_mul interval).mpr high
      omega
    have more := floor_largest (by omega) step fit
    have bigger : lots * c.step ≤ floorToStep c.qty n c.step := Int.mul_le_mul_of_nonneg_right more (by omega)
    have pos : 0 < lots * c.step := Int.mul_pos some' step
    refine ⟨sliceUp c (floorToStep c.qty n c.step) n.toNat 0 0, ?_⟩
    unfold twap
    rw [parent_accepted step on limit]
    simp only [eq]
    rw [ite_eq_right (by omega), ite_eq_right (by omega)]
    have good := twap_describes (c := c) step interval (by omega) (by rw [eq]; omega)
    rw [eq] at good
    rw [(valid_iff _ _ _ _).mpr good]
theorem exe_r6_reached : EXE_R6.Reached := ⟨⟨10, 1, 1, 0, 1, none, 0, 180, 60⟩, by simp [EXE_R6]⟩

/-! ## The two judges of the package check -/

theorem pkg_exe_r2 : PKG_EXE_R2.Always := by
  intro c _
  simp only [PKG_EXE_R2, judgePlan, on_step]
  by_cases off : c.parent.qty % c.parent.step = 0
  · simp only [off, ne_eq, not_true, ite_false, false_implies, true_implies, true_and]
    cases v : c.validate <;> cases p : c.plan <;>
      simp [← valid_iff, Option.isNone_iff_eq_none]
  · simp [off]
theorem pkg_exe_r2_reached : PKG_EXE_R2.Reached := ⟨⟨offStep, .returned, .returned⟩, by simp [PKG_EXE_R2, offStep]⟩

theorem pkg_exe_r3 : PKG_EXE_R3.Always := by
  intro c made
  simp only [PKG_EXE_R3] at made ⊢
  unfold judgeDecision
  cases d : c.decided with
  | send child => simpa using sent_iff c.desk child (made child d)
  | wait u => simp
  | finish => simp
  | refuse => simp
  | nothing => simp
theorem pkg_exe_r3_reached : PKG_EXE_R3.Reached := ⟨⟨⟨.buy, none, [], 0⟩, 0, .finish⟩, by simp [PKG_EXE_R3]⟩

end Exec
