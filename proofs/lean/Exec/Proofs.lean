import Exec.Spec
/-! Proofs of `Spec.lean`: per rule one theorem that it always holds, and one that some input reaches
it. -/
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

/-- What `check_parent` says of a parent without a limit price. -/
theorem step_checked {qty step : Int} (pos : 0 < step) :
    (OnStep qty step → checkParent qty step 1 none = none) ∧ (¬OnStep qty step → checkParent qty step 1 none = some .qty) := by
  have least : ¬ step ≤ 0 := by omega
  constructor <;> intro h <;> rw [on_step] at h <;> simp [checkParent, least, h]

theorem exe_r4 : EXE_R4.Always := by
  rintro c ⟨step, _⟩
  refine ⟨fun off => ⟨.qty, by simp only [runPlan, (step_checked step).2 off]⟩, fun on => ?_⟩
  rw [← valid_iff]
  simp only [runPlan, (step_checked step).1 on]
  cases validatePlan c.qty c.start c.stop c.slices <;> simp

/-- 1.05 at step 0.1, planned as 0.5 + 0.55, through an algorithm that does not look at the step. -/
def offStep : PlanCase :=
  ⟨10, 105, 0, 60, [⟨0, 0, 50, .market, none⟩, ⟨1, 30, 55, .market, none⟩]⟩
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

/-- A whole number of steps reaches `value` exactly when it is at least `stepsTo`. -/
theorem steps_to {value step lots : Int} (pos : 0 < step) : stepsTo value step ≤ lots ↔ value ≤ lots * step := by
  have parts := Int.mul_ediv_add_emod value step
  have rest0 := Int.emod_nonneg value (Int.ne_of_gt pos)
  have rest1 := Int.emod_lt_of_pos value pos
  rw [Int.mul_comm] at parts
  unfold stepsTo
  constructor
  · intro enough
    split at enough
    · have := Int.mul_le_mul_of_nonneg_right enough (Int.le_of_lt pos); omega
    · have := Int.mul_le_mul_of_nonneg_right enough (Int.le_of_lt pos)
      rw [Int.add_mul] at this; omega
  · intro reach
    have low : value / step ≤ lots := by
      have := Int.ediv_le_ediv pos reach
      rwa [Int.mul_ediv_cancel _ (Int.ne_of_gt pos)] at this
    split
    · exact low
    · have : value / step ≠ lots := by intro e; subst e; omega
      omega

/-- A slice of `lots` steps clears both minimums exactly when it is at least the smallest slice. -/
theorem least_lots {c : WorkCase} (sound : Sound c) {lots : Int} :
    leastLots c ≤ lots ↔ 0 < lots ∧ c.minQty ≤ lots * c.step ∧
      ∀ p : Int, c.price = some p → c.minNotional ≤ lots * c.step * p := by
  obtain ⟨_, step, _, notional, _, price⟩ := sound
  have byQty := steps_to (value := c.minQty) (lots := lots) step
  cases is : c.price with
  | none => simp only [leastLots, is]; simp; omega
  | some p =>
    have pos := price p is
    have byWorth := steps_to (value := c.minNotional) (lots := lots) (Int.mul_pos step pos)
    rw [← Int.mul_assoc] at byWorth
    simp only [leastLots, is, Option.some.injEq, forall_eq']
    split
    · omega
    · have free : 0 < lots → 0 ≤ lots * c.step * p := fun some' =>
        Int.mul_nonneg (Int.mul_nonneg (by omega) (by omega)) (by omega)
      constructor
      · intro h; have := free (by omega); omega
      · intro h; omega

/-- `m` slices work exactly when the smallest slice fits `m` times. -/
theorem works_iff {c : WorkCase} (sound : Sound c) {m : Int} :
    Works c m ↔ 0 < m ∧ m ≤ c.qty / (leastLots c * c.step) := by
  have least := (least_lots sound).mp (Int.le_refl _)
  have step := sound.2.1
  have slice : 0 < leastLots c * c.step := Int.mul_pos least.1 step
  rw [Int.le_ediv_iff_mul_le slice]
  constructor
  · rintro ⟨pos, lots, some', fit, clear⟩
    have fewer := (least_lots sound).mpr ⟨some', clear⟩
    have smaller := Int.mul_le_mul_of_nonneg_right fewer (Int.le_of_lt step)
    have := Int.mul_le_mul_of_nonneg_right smaller (Int.le_of_lt pos)
    refine ⟨pos, ?_⟩
    rw [Int.mul_comm m]; omega
  · rintro ⟨pos, fit⟩
    rw [Int.mul_comm m] at fit
    exact ⟨pos, leastLots c, least.1, fit, least.2⟩

/-- The answer is the largest workable number of slices, for every order there is. -/
theorem names_largest {c : WorkCase} (sound : Sound c) : Largest c (largestWorkableN c) := by
  have n0 : 0 ≤ c.n := sound.2.2.2.2.1
  unfold largestWorkableN
  refine ⟨by omega, by omega, ?_, fun m small works => ?_⟩
  · by_cases none' : max 0 (min c.n (c.qty / (leastLots c * c.step))) = 0
    · exact .inl none'
    · exact .inr ((works_iff sound).mpr ⟨by omega, by omega⟩)
  · have := (works_iff sound).mp works; omega

/-- Quantity 30000, step 1, minimum 1.5, 20000 slices: 15000, 5000 below the division it starts from. -/
def longWalk : WorkCase := ⟨300000, 10, 15, 0, none, 20000⟩

/-- Quantity 2, step 1, minimum 0, 3 slices: 2, because a slice is one step at least. -/
def noMinimum : WorkCase := ⟨2, 1, 0, 0, none, 3⟩

/-- Quantity 30, step 1, minimum 1.5, 20 slices: 15. -/
def shortWalk : WorkCase := ⟨300, 10, 15, 0, none, 20⟩

theorem exe_r5 : EXE_R5.Always := fun _ sound => names_largest sound
theorem exe_r5_reached : EXE_R5.Reached := ⟨longWalk, by simp [EXE_R5, Sound, longWalk]⟩

theorem exe_r7 : EXE_R7.Always := fun _ applies => names_largest applies.1
theorem exe_r7_reached : EXE_R7.Reached := by
  refine ⟨noMinimum, by simp [Sound, noMinimum], fun w m largest small _ _ => ?_⟩
  have := largest.1
  simp only [noMinimum] at small; omega

theorem exe_r8 : EXE_R8.Always := fun _ applies => names_largest applies.1
theorem exe_r8_reached : EXE_R8.Reached := by
  refine ⟨shortWalk, by simp [Sound, shortWalk], fun w m largest small _ _ => ?_, by decide⟩
  have := largest.1
  simp only [shortWalk] at small; omega

/-! ## The plan of an algorithm that calls `standard_slices` -/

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
