import Profile.Spec
/-! The proofs of `Profile/Spec.lean`. -/
namespace Profile

/-! ### One order -/

theorem whole_eq (o : Order) : done o + rest o = Whole o := by
  unfold rest Whole done Filled
  split <;> omega

theorem split_fills (s : Int) (fills : List (Int × Int)) :
    (fills.map (·.2)).sum - ((fills.filter (fun f => decide (f.1 < s))).map (·.2)).sum =
      ((fills.filter (fun f => decide (s ≤ f.1))).map (·.2)).sum := by
  induction fills with
  | nil => simp
  | cons f fs ih =>
    by_cases h : f.1 < s
    · have h' : ¬ s ≤ f.1 := by omega
      simp [h, h'] at ih ⊢; omega
    · have h' : s ≤ f.1 := by omega
      simp [h, h'] at ih ⊢; omega

theorem taken_eq (s : Int) (o : Order) : countsSince s o = Taken s o := by
  have a := split_fills s o.fills
  have b := whole_eq o
  unfold countsSince Taken
  unfold done at b ⊢
  unfold Filled
  omega

theorem whole_sum (c : Case) : (c.orders.map (fun o => done o + rest o)).sum = (c.orders.map Whole).sum := by
  congr 1; exact List.map_congr_left (fun o _ => whole_eq o)

theorem taken_sum (c : Case) (s : Int) : (c.orders.map (countsSince s)).sum = (c.orders.map (Taken s)).sum := by
  congr 1; exact List.map_congr_left (fun o _ => taken_eq s o)

theorem taken_value (c : Case) (s : Int) : (c.orders.map (fun o => countsSince s o * o.price.getD 0)).sum =
    (c.orders.map (fun o => Taken s o * o.price.getD 0)).sum := by
  congr 1; exact List.map_congr_left (fun o _ => by rw [taken_eq])

/-! ### The interval -/

theorem since_eq {c : Case} {s : Int} (pace : 0 < c.pace) (h : Interval c s) : since c = s := by
  obtain ⟨⟨k, rfl⟩, low, high⟩ := h
  have : (c.now - c.start) / c.pace = k := by
    have up : k ≤ (c.now - c.start) / c.pace := (Int.le_ediv_iff_mul_le pace).mpr (by omega)
    have down : (c.now - c.start) / c.pace < k + 1 :=
      (Int.ediv_lt_iff_lt_mul pace).mpr (by rw [Int.add_mul, Int.one_mul]; omega)
    omega
  unfold since; rw [this]

/-! ### The smallest room -/

theorem smallest_le (m : Int × Why) (rs : List (Int × Why)) :
    (smallest m rs).1 ≤ m.1 ∧ ∀ r ∈ rs, (smallest m rs).1 ≤ r.1 := by
  induction rs generalizing m with
  | nil => simp [smallest]
  | cons r rs ih =>
    unfold smallest
    split
    · rename_i h
      refine ⟨by have := (ih r).1; omega, ?_⟩
      intro x hx
      rcases List.mem_cons.mp hx with rfl | hx
      · exact (ih x).1
      · exact (ih r).2 x hx
    · rename_i h
      refine ⟨(ih m).1, ?_⟩
      intro x hx
      rcases List.mem_cons.mp hx with rfl | hx
      · have := (ih m).1; omega
      · exact (ih m).2 x hx

theorem le_smallest {n : Int} (m : Int × Why) (rs : List (Int × Why)) (first : n ≤ m.1) (all : ∀ r ∈ rs, n ≤ r.1) :
    n ≤ (smallest m rs).1 := by
  induction rs generalizing m with
  | nil => simpa [smallest] using first
  | cons r rs ih =>
    unfold smallest
    split
    · exact ih r (all r (by simp)) (fun x hx => all x (by simp [hx]))
    · exact ih m first (fun x hx => all x (by simp [hx]))

/-- `n` whole steps fit into each room of the profile. -/
def InRooms (c : Case) (n : Int) : Prop :=
  n ≤ orderRoom c ∧ n ≤ sliceRoom c ∧ (∀ cap, c.value = some cap → n ≤ valueRoom c cap) ∧
  (∀ v, c.volume = some v → n ≤ volumeRoom c v) ∧ (∀ m, c.most = some m → n ≤ m / c.step)

theorem in_rooms (c : Case) (n : Int) : InRooms c n ↔ n ≤ orderRoom c ∧ ∀ r ∈ moreRooms c, n ≤ r.1 := by
  unfold InRooms moreRooms
  constructor
  · rintro ⟨a, b, v, w, m⟩
    refine ⟨a, ?_⟩
    intro r hr
    simp only [List.mem_append, List.mem_singleton, Option.mem_toList, Option.map_eq_some_iff] at hr
    rcases hr with ((rfl | ⟨x, hx, rfl⟩) | ⟨x, hx, rfl⟩) | ⟨x, hx, rfl⟩
    · exact b
    · exact v x hx
    · exact w x hx
    · exact m x hx
  · rintro ⟨a, all⟩
    refine ⟨a, all (sliceRoom c, .slice) (by simp), ?_, ?_, ?_⟩
    · intro x hx; exact all (valueRoom c x, .slice) (by simp [hx])
    · intro x hx; exact all (volumeRoom c x, .volume) (by simp [hx])
    · intro x hx; exact all (x / c.step, .venue) (by simp [hx])

/-- A positive answer is a whole number of steps that fits into every room. -/
theorem answer_fits {c : Case} (pos : 0 < (largest c).1) :
    ∃ n : Int, (largest c).1 = n * c.step ∧ InRooms c n ∧ c.least ≤ n * c.step := by
  have low := smallest_le (orderRoom c, .order) (moreRooms c)
  unfold largest at pos ⊢
  simp only at pos ⊢
  split at pos
  · omega
  · rename_i h
    rw [ite_eq_right h]
    exact ⟨_, rfl, (in_rooms c _).mpr low, by omega⟩

/-- An order that fits into every room is never above the answer. -/
theorem answer_largest {c : Case} (step : 0 < c.step) {n : Int} (pos : 0 < n * c.step) (least : c.least ≤ n * c.step)
    (fits : InRooms c n) : n * c.step ≤ (largest c).1 := by
  obtain ⟨first, all⟩ := (in_rooms c n).mp fits
  have le := le_smallest (orderRoom c, .order) (moreRooms c) first all
  have grow := Int.mul_le_mul_of_nonneg_right le (Int.le_of_lt step)
  unfold largest
  simp only
  rw [ite_eq_right (by omega)]
  exact grow

/-! ### Each room -/

theorem order_room {c : Case} (step : 0 < c.step) (n : Int) : n ≤ orderRoom c ↔ FitsOrder c (n * c.step) := by
  unfold orderRoom FitsOrder
  rw [Int.le_ediv_iff_mul_le step, whole_sum]
  omega

theorem scaled (n step scale used room : Int) :
    n * (scale * step) ≤ room - used * scale ↔ (used + n * step) * scale ≤ room := by
  have : (used + n * step) * scale = used * scale + n * (scale * step) := by
    rw [Int.add_mul, Int.mul_assoc, Int.mul_comm step scale]
  omega

theorem slice_room {c : Case} {s : Int} (h : Sound c) (i : Interval c s) (n : Int) :
    n ≤ sliceRoom c ↔ FitsShare c s (n * c.step) := by
  unfold sliceRoom FitsShare
  rw [Int.le_ediv_iff_mul_le (Int.mul_pos h.2.2.2 h.2.1), since_eq h.1 i, taken_sum]
  exact scaled ..

theorem volume_room {c : Case} (h : Sound c) (n : Int) :
    (∀ v, c.volume = some v → n ≤ volumeRoom c v) ↔ FitsVolume c (n * c.step) := by
  unfold FitsVolume
  refine forall_congr' (fun v => forall_congr' (fun _ => ?_))
  unfold volumeRoom volumeOf
  rw [Int.le_ediv_iff_mul_le (Int.mul_pos h.2.2.2 h.2.1), taken_sum]
  exact scaled ..

theorem value_room {c : Case} {s : Int} (h : Sound c) (i : Interval c s) {n : Int} (pos : 0 < n * c.step) :
    (∀ cap, c.value = some cap → n ≤ valueRoom c cap) ↔ FitsValue c s (n * c.step) := by
  unfold FitsValue
  refine forall_congr' (fun cap => forall_congr' (fun _ => ?_))
  have n0 : 0 < n := Int.pos_of_mul_pos_left pos h.2.1
  have worth : 0 < c.price * c.step := Int.mul_pos h.2.2.1 h.2.1
  have cost : 0 < n * (c.price * c.step) := Int.mul_pos n0 worth
  have same : n * c.step * c.price = n * (c.price * c.step) := by rw [Int.mul_assoc, Int.mul_comm c.step c.price]
  unfold valueRoom
  rw [since_eq h.1 i]
  split
  · rename_i any
    obtain ⟨o, mem, ho⟩ := List.any_eq_true.mp any
    simp only [Bool.and_eq_true, decide_eq_true_eq, Option.isNone_iff_eq_none] at ho
    rw [taken_eq] at ho
    constructor
    · intro; omega
    · intro ⟨known, _⟩; exact absurd ho.2 (known o mem ho.1)
  · rename_i none_
    have known : ∀ o ∈ c.orders, Taken s o ≠ 0 → o.price ≠ none := by
      intro o mem taken unknown
      apply none_
      apply List.any_eq_true.mpr
      refine ⟨o, mem, ?_⟩
      simp only [Bool.and_eq_true, decide_eq_true_eq, Option.isNone_iff_eq_none]
      rw [taken_eq]; exact ⟨taken, unknown⟩
    simp only
    rw [taken_value]
    split
    · constructor
      · intro; omega
      · intro ⟨_, le⟩; omega
    · rw [Int.le_ediv_iff_mul_le worth]
      constructor
      · intro le; exact ⟨known, by omega⟩
      · intro ⟨_, le⟩; omega

/-! ### The rules -/

theorem exp_r4 : EXP_R4.Always := by
  rintro ⟨c, s⟩ ⟨h, i⟩
  simp only at h i
  constructor
  · intro pos
    obtain ⟨n, eq, fits, _⟩ := answer_fits pos
    simp only
    rw [eq]; exact (order_room h.2.1 n).mp fits.1
  · rintro x ⟨pos, ⟨n, rfl⟩, least, most, order, share, value, volume⟩
    refine answer_largest h.2.1 pos least ⟨(order_room h.2.1 n).mpr order, (slice_room h i n).mpr share,
      (value_room h i pos).mpr value, (volume_room h n).mpr volume, ?_⟩
    intro m hm; exact (Int.le_ediv_iff_mul_le h.2.1).mpr (most m hm)

theorem exp_r5 : EXP_R5.Always := by
  rintro ⟨c, s⟩ ⟨h, i⟩ pos
  simp only at h i pos ⊢
  obtain ⟨n, eq, fits, least⟩ := answer_fits pos
  rw [eq] at pos ⊢
  exact ⟨(slice_room h i n).mp fits.2.1, (value_room h i pos).mp fits.2.2.1, ⟨n, rfl⟩, least⟩

theorem exp_r6 : EXP_R6.Always := by
  intro c h pos
  obtain ⟨n, eq, fits, _⟩ := answer_fits pos
  rw [eq]; exact (volume_room h n).mp fits.2.2.2.1

/-! ### The due amounts -/

theorem elapsed_mono (r : Run) {a b : Int} (le : a ≤ b) (pieces : ∀ p ∈ r.pieces, p.1 ≤ p.2) :
    0 ≤ elapsed r a ∧ elapsed r a ≤ elapsed r b := by
  unfold elapsed
  revert pieces
  induction r.pieces with
  | nil => intro _; simp
  | cons p ps ih =>
    intro pieces
    have here := pieces p (by simp)
    have ih := ih (fun q hq => pieces q (by simp [hq]))
    by_cases ha : p.1 < a <;> by_cases hb : p.1 < b <;> simp [ha, hb] at ih ⊢ <;> omega

theorem due_even {qty step slices k : Int} (s0 : 0 < step) (n0 : 0 < slices) (k1 : k < slices) :
    (∃ n : Int, dueAt qty step slices k = n * step) ∧ dueAt qty step slices k * slices ≤ qty * k ∧
      qty * k < (dueAt qty step slices k + step) * slices := by
  unfold dueAt
  rw [ite_eq_right (by omega)]
  have unit : 0 < step * slices := Int.mul_pos s0 n0
  have low := Int.ediv_mul_le (qty * k) (Int.ne_of_gt unit)
  have high := Int.lt_ediv_add_one_mul_self (qty * k) unit
  refine ⟨⟨_, rfl⟩, by rw [Int.mul_assoc]; exact low, ?_⟩
  have : (qty * k / (step * slices) * step + step) * slices = (qty * k / (step * slices) + 1) * (step * slices) := by
    rw [Int.add_mul, Int.add_mul, Int.mul_assoc, Int.one_mul]
  omega

theorem due_le {qty step slices k : Int} (q0 : 0 ≤ qty) (s0 : 0 < step) (n0 : 0 < slices) : dueAt qty step slices k ≤ qty := by
  by_cases h : k < slices
  · have ⟨_, low, _⟩ := due_even (qty := qty) s0 n0 h
    have : qty * k ≤ qty * slices := Int.mul_le_mul_of_nonneg_left (by omega) q0
    exact Int.le_of_mul_le_mul_right (by omega) n0
  · unfold dueAt; rw [ite_eq_left (by omega)]; exact Int.le_refl _

theorem due_mono {qty step slices k l : Int} (q0 : 0 ≤ qty) (s0 : 0 < step) (n0 : 0 < slices) (kl : k ≤ l) :
    dueAt qty step slices k ≤ dueAt qty step slices l := by
  by_cases h : l < slices
  · unfold dueAt
    rw [ite_eq_right (by omega), ite_eq_right (by omega)]
    refine Int.mul_le_mul_of_nonneg_right ?_ (Int.le_of_lt s0)
    exact Int.ediv_le_ediv (Int.mul_pos s0 n0) (Int.mul_le_mul_of_nonneg_left kl q0)
  · have := due_le (k := k) q0 s0 n0
    have e : dueAt qty step slices l = qty := by unfold dueAt; rw [ite_eq_left (by omega)]
    omega

theorem exp_r8 : EXP_R8.Always := by
  rintro ⟨r, a, b⟩ ⟨pace, slices, step, qty, pieces, le⟩
  simp only at pace slices step qty pieces le ⊢
  have mono := (elapsed_mono r le pieces).2
  have more : sliceAt r a ≤ sliceAt r b := by
    have := Int.ediv_le_ediv pace mono
    unfold sliceAt; omega
  refine ⟨due_mono qty step slices more, due_le qty step slices, ?_, ?_⟩
  · intro k lt eq
    unfold due; rw [eq]
    exact due_even step slices lt
  · intro eq
    unfold due dueAt; rw [eq, ite_eq_left (Int.le_refl _)]

/-! ### Each rule applies to something -/

/-- The example of the issue at 13:00:00: 3 of 10 are filled and at most 2 may go out in one interval. -/
def example_ : Case :=
  ⟨240, 0, 60, 10, 1, 15001, 10, 2, some 45003, some ⟨3, 1800, [(60, 200)]⟩, 1, some 500, [⟨3, 3, [(0, 3)], true, some 15000⟩]⟩

theorem sound_example : Sound example_ := by unfold Sound; decide
theorem interval_example : Interval example_ 240 := ⟨⟨4, by decide⟩, by decide, by decide⟩

theorem exp_r4_reached : EXP_R4.Reached := ⟨(example_, 240), sound_example, interval_example⟩
theorem exp_r5_reached : EXP_R5.Reached := ⟨(example_, 240), sound_example, interval_example⟩
theorem exp_r6_reached : EXP_R6.Reached := ⟨example_, sound_example⟩
theorem exp_r8_reached : EXP_R8.Reached :=
  ⟨(⟨[(0, 240), (5640, 11040)], 60, 10, 10, 1⟩, 210, 5640), by
    refine ⟨by decide, by decide, by decide, by decide, ?_, by decide⟩
    simp only
    decide⟩

end Profile
