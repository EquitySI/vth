import Limit.Spec
/-! The proofs of `Limit/Spec.lean`. -/
namespace Limit

/-- Two whole ticks less than one tick apart are the same one. -/
theorem same_tick {a b t : Int} (up : a * t < b * t + t) (down : b * t < a * t + t) (pos : 0 < t) : a = b := by
  have e (x : Int) : x * t + t = (x + 1) * t := by rw [Int.add_mul, Int.one_mul]
  have h1 : a < b + 1 := Int.lt_of_mul_lt_mul_right (by rw [← e]; exact up) (Int.le_of_lt pos)
  have h2 : b < a + 1 := Int.lt_of_mul_lt_mul_right (by rw [← e]; exact down) (Int.le_of_lt pos)
  omega

theorem price_on_the_tick (c : Case) (close : 0 < c.close) (tick : 0 < c.tick) :
    OnTheTick c (limitPrice c.side c.close c.tick) := by
  have cut : c.close.tdiv c.tick = c.close / c.tick := Int.tdiv_eq_ediv_of_nonneg (Int.le_of_lt close)
  have whole : c.close / c.tick * c.tick + c.close % c.tick = c.close := Int.ediv_mul_add_emod c.close c.tick
  have low := Int.emod_nonneg c.close (Int.ne_of_gt tick)
  have high := Int.emod_lt_of_pos c.close tick
  have more : (c.close / c.tick + 1) * c.tick = c.close / c.tick * c.tick + c.tick := by rw [Int.add_mul, Int.one_mul]
  unfold limitPrice OnTheTick
  simp only [cut]
  split
  · rename_i h
    refine ⟨⟨_, rfl⟩, fun _ => ?_, fun s => ?_⟩
    · rw [more]; omega
    · rw [h.1] at s; cases s
  · rename_i h
    refine ⟨⟨_, rfl⟩, fun s => ?_, fun _ => ?_⟩
    · have : ¬ c.close / c.tick * c.tick < c.close := fun lt => h ⟨s, lt⟩
      omega
    · omega

theorem one_price {c : Case} {p q : Int} (tick : 0 < c.tick) (hp : OnTheTick c p) (hq : OnTheTick c q) : p = q := by
  obtain ⟨⟨n, rfl⟩, bp, sp⟩ := hp
  obtain ⟨⟨m, rfl⟩, bq, sq⟩ := hq
  have : n = m := by
    cases side : c.side with
    | buy =>
      have := bp side; have := bq side
      exact same_tick (by omega) (by omega) tick
    | sell =>
      have := sp side; have := sq side
      exact same_tick (by omega) (by omega) tick
  rw [this]

theorem lots {c : Case} (qty : 0 < c.qty) : c.qty.tmod c.lot = 0 ↔ ∃ n : Int, c.qty = n * c.lot := by
  rw [Int.tmod_eq_emod_of_nonneg (Int.le_of_lt qty)]
  constructor
  · intro h
    exact ⟨c.qty / c.lot, (Int.ediv_mul_cancel (Int.dvd_of_emod_eq_zero h)).symm⟩
  · rintro ⟨n, h⟩
    rw [h]; exact Int.mul_emod_left n c.lot

theorem liv_r21 : LIV_R21.Always := by
  rintro c ⟨close, tick, _⟩
  have at_ := price_on_the_tick c close tick
  constructor
  · intro p sent
    unfold atTheClose at sent
    simp only at sent
    split at sent
    · cases sent
    · rename_i whole
      split at sent
      · cases sent
      · split at sent
        · cases sent
        · cases sent
          have qty : 0 < c.qty := by omega
          exact ⟨at_, by omega, qty, (lots qty).mp (by omega), by omega⟩
  · intro p on pos qty whole value
    have same : limitPrice c.side c.close c.tick = p := one_price tick at_ on
    have even := (lots qty).mpr whole
    unfold atTheClose
    simp only [same]
    rw [ite_eq_right (by omega), ite_eq_right (by omega), ite_eq_right (by omega)]
theorem liv_r21_reached : LIV_R21.Reached :=
  ⟨⟨.buy, 100, 25040, 100, 100, 2510000⟩, by simp [LIV_R21]⟩

end Limit
