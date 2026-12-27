import Caps.Spec
/-! The proofs that the model of `Caps/Model.lean` keeps the promises of `Caps/Spec.lean`. -/
namespace Caps

/-! ## The day -/

theorem same_day (a b : Int) : SameDay a b ↔ a / dayLength = b / dayLength := by
  unfold SameDay dayLength
  constructor
  · rintro ⟨day, h⟩; omega
  · intro h; exact ⟨a / 86400000, by omega⟩

instance (a b : Int) : Decidable (SameDay a b) := decidable_of_iff _ (same_day a b).symm

theorem today_cons (now : Int) (s : Send) (rest : List Send) :
    (s :: rest).filter (fun s => decide (s.at_ / dayLength = now / dayLength)) =
      if SameDay s.at_ now then s :: rest.filter (fun s => decide (s.at_ / dayLength = now / dayLength))
      else rest.filter (fun s => decide (s.at_ / dayLength = now / dayLength)) := by
  by_cases h : SameDay s.at_ now
  · rw [List.filter_cons_of_pos (by simpa using (same_day _ _).mp h), ite_eq_left h]
  · rw [List.filter_cons_of_neg (by simpa using fun e => h ((same_day _ _).mpr e)), ite_eq_right h]

theorem counted {now : Int} {sends : List Send} {n : Nat} (h : Counted now sends n) :
    (sends.filter fun s => decide (s.at_ / dayLength = now / dayLength)).length = n := by
  induction h with
  | nil => rfl
  | today day _ ih => rw [today_cons, ite_eq_left day, List.length_cons, ih]
  | other day _ ih => rw [today_cons, ite_eq_right day, ih]

/-- The sum the code adds up from the left. -/
theorem worth {now : Int} {sends : List Send} {total : Int} (h : Worth now sends total) :
    (sends.filter fun s => decide (s.at_ / dayLength = now / dayLength)).any (·.value.isNone) = false ∧
    ((sends.filter fun s => decide (s.at_ / dayLength = now / dayLength)).filterMap (·.value)).sum = total := by
  induction h with
  | nil => exact ⟨rfl, rfl⟩
  | today day v _ ih => rw [today_cons, ite_eq_left day]; simp [v, ih.1, ih.2]
  | other day _ ih => rw [today_cons, ite_eq_right day]; exact ih

theorem worth_of (now : Int) (sends : List Send)
    (h : (sends.filter fun s => decide (s.at_ / dayLength = now / dayLength)).any (·.value.isNone) = false) :
    Worth now sends ((sends.filter fun s => decide (s.at_ / dayLength = now / dayLength)).filterMap (·.value)).sum := by
  induction sends with
  | nil => exact .nil
  | cons s rest ih =>
    rw [today_cons] at h ⊢
    by_cases day : SameDay s.at_ now
    · rw [ite_eq_left day] at h ⊢
      cases v : s.value with
      | none => simp [v] at h
      | some v' =>
        simp only [List.any_cons, v, Option.isNone_some, Bool.false_or] at h
        simp only [List.filterMap_cons, v, List.sum_cons]
        exact .today day v (ih h)
    · rw [ite_eq_right day] at h ⊢
      exact .other day (ih h)

theorem exactSum_eq : ∀ (values : List Int) (start total : Int), exactSum start values = some total →
    total = start + values.sum := by
  intro values
  induction values with
  | nil => intro start total h; simp [exactSum] at h; simp [h]
  | cons v rest ih =>
    intro start total h
    unfold exactSum at h
    split at h
    · have := ih _ _ h; simp only [List.sum_cons]; omega
    · cases h

theorem exactSum_some : ∀ (values : List Int) (start : Int), (∀ v ∈ values, 0 ≤ v) → 0 ≤ start →
    start + values.sum < 10 ^ 60 → exactSum start values = some (start + values.sum) := by
  intro values
  induction values with
  | nil => intro start _ _ _; simp [exactSum]
  | cons v rest ih =>
    intro start pos s0 small
    have v0 : 0 ≤ v := pos v (by simp)
    have rest0 : 0 ≤ rest.sum := by
      clear ih small
      induction rest with
      | nil => simp
      | cons w more ih' =>
        have := pos w (by simp)
        have := ih' (fun x hx => pos x (by simp only [List.mem_cons] at hx ⊢; rcases hx with h | h <;> simp [h]))
        simp only [List.sum_cons]; omega
    simp only [List.sum_cons] at small ⊢
    unfold exactSum
    rw [ite_eq_left (by simp only [fits, decide_eq_true_eq]; omega),
      ih (start + v) (fun x hx => pos x (by simp [hx])) (by omega) (by omega)]
    congr 1; omega

/-! ## The price -/

theorem larger_of (a : Int) (b : Option Int) (p : Int) (h : highest none (a :: b.toList) = some p) : Larger p a b := by
  cases b with
  | none => simp [highest] at h; subst h; exact ⟨by omega, by simp, .inl rfl⟩
  | some x =>
    simp only [Option.toList, highest] at h
    split at h <;> cases h
    · exact ⟨by omega, by intro y e; cases e; omega, .inr rfl⟩
    · exact ⟨by omega, by intro y e; cases e; omega, .inl rfl⟩

theorem larger_unique {a p q : Int} {b : Option Int} (hp : Larger p a b) (hq : Larger q a b) : p = q := by
  obtain ⟨p1, p2, p3⟩ := hp; obtain ⟨q1, q2, q3⟩ := hq
  rcases p3 with rfl | p3 <;> rcases q3 with rfl | q3
  · rfl
  · have := p2 _ q3; omega
  · have := q2 _ p3; omega
  · rw [p3] at q3; cases q3; rfl

theorem no_data {c : Case} : noData c = true ↔ NoData c := by
  unfold noData NoData; cases c.live <;> cases c.gap <;> simp

theorem asks_of {c : Case} : asks c = true ↔ needsTouch c = true ∧ ¬NoData c := by
  rw [← no_data]; unfold asks; cases needsTouch c <;> cases noData c <;> simp

/-- The touch as `submit` hands it to `trustedPrice`. -/
def read (c : Case) : Option Touch := if asks c then c.touch else none

theorem trusted_of {c : Case} {p : Int} (priced : ¬(c.type = .limit ∧ c.limit = none))
    (some' : ¬(NoData c ∧ c.type = .market)) (good : asks c = true → c.touch ≠ none)
    (h : trustedPrice c (read c) = some p) : Trusted c p := by
  by_cases gap : NoData c
  · have ty : c.type = .limit := by cases ty : c.type with
      | market => exact absurd ⟨gap, ty⟩ some'
      | limit => rfl
    have not' : asks c = false := by
      cases a : asks c with
      | true => exact absurd gap (asks_of.mp a).2
      | false => rfl
    cases l : c.limit with
    | none => exact absurd ⟨ty, l⟩ priced
    | some x =>
      cases sd : c.side <;> simp [trustedPrice, candidates, read, ty, not', l, sd, highest] at h <;>
        exact .inl ⟨ty, .inr gap, by rw [l, h]⟩
  · cases ty : c.type <;> cases sd : c.side
    · have need : asks c = true := asks_of.mpr ⟨by simp [needsTouch, ty], gap⟩
      obtain ⟨t, ht⟩ := Option.ne_none_iff_exists'.mp (good need)
      simp only [trustedPrice, candidates, read, ty, sd, need, ht, ite_true] at h
      exact .inr (.inr (.inl ⟨gap, ty, sd, t, ht, larger_of _ _ _ (by simpa using h)⟩))
    · have need : asks c = true := asks_of.mpr ⟨by simp [needsTouch, ty], gap⟩
      obtain ⟨t, ht⟩ := Option.ne_none_iff_exists'.mp (good need)
      simp only [trustedPrice, candidates, read, ty, sd, need, ht, ite_true] at h
      exact .inr (.inr (.inr ⟨gap, ty, sd, t, ht, larger_of _ _ _ (by simpa using h)⟩))
    · cases l : c.limit with
      | none => exact absurd ⟨ty, l⟩ priced
      | some x =>
        simp [trustedPrice, candidates, ty, sd, l, highest] at h
        exact .inl ⟨ty, .inl sd, by rw [l, h]⟩
    · have need : asks c = true := asks_of.mpr ⟨by simp [needsTouch, sd], gap⟩
      obtain ⟨t, ht⟩ := Option.ne_none_iff_exists'.mp (good need)
      cases l : c.limit with
      | none => exact absurd ⟨ty, l⟩ priced
      | some x =>
        simp only [trustedPrice, candidates, read, ty, sd, need, ht, l, ite_true] at h
        exact .inr (.inl ⟨gap, ty, sd, x, t, l, ht, larger_of _ _ _ (by simpa using h)⟩)

theorem usable_of {c : Case} : touchProblem c.touch c.now = none ↔ Usable c := by
  unfold touchProblem Usable maxAge
  cases ht : c.touch with
  | none => simp
  | some t =>
    simp only [Option.some.injEq]
    constructor
    · intro h
      split at h; · cases h
      split at h; · cases h
      split at h; · cases h
      rename_i named order age
      exact ⟨t, rfl, by simpa using named, by omega, by omega, by omega, by omega, by omega⟩
    · rintro ⟨_, rfl, named, b, a, ba, x, y⟩
      rw [ite_eq_right (by simp [named]), ite_eq_right (by omega), ite_eq_right (by omega)]

theorem trusted_unique {c : Case} {p q : Int} (hp : Trusted c p) (hq : Trusted c q) : p = q := by
  unfold Trusted at hp hq
  by_cases gap : NoData c
  · simp only [gap, or_true, true_and, not_true, false_and, or_false] at hp hq
    rw [hp.2] at hq; exact Option.some.inj hq.2
  · cases ty : c.type <;> cases sd : c.side <;> simp only [ty, sd, gap] at hp hq <;> simp at hp hq
    · obtain ⟨t, e, l⟩ := hp; obtain ⟨t', e', l'⟩ := hq
      rw [e] at e'; cases e'; exact larger_unique l l'
    · obtain ⟨t, e, l⟩ := hp; obtain ⟨t', e', l'⟩ := hq
      rw [e] at e'; cases e'; exact larger_unique l l'
    · rw [hp] at hq; cases hq; rfl
    · obtain ⟨x, el, t, e, l⟩ := hp; obtain ⟨x', el', t', e', l'⟩ := hq
      rw [e] at e'; cases e'; rw [el] at el'; cases el'; exact larger_unique l l'

theorem highest_from (b : Int) : ∀ l : List Int, ∃ q, highest (some b) l = some q := by
  intro l
  induction l generalizing b with
  | nil => exact ⟨b, rfl⟩
  | cons x rest ih => exact ih _

/-- An order with its touch, and its limit when it has one, has a trusted price. -/
theorem price_some {c : Case} (priced : ¬(c.type = .limit ∧ c.limit = none)) (some' : ¬(NoData c ∧ c.type = .market))
    (touched : asks c = true → touchProblem c.touch c.now = none) :
    ∃ p, trustedPrice c (read c) = some p := by
  unfold trustedPrice candidates read
  cases ty : c.type with
  | limit =>
    cases l : c.limit with
    | none => exact absurd ⟨ty, l⟩ priced
    | some x => exact highest_from x _
  | market =>
    have need : asks c = true := asks_of.mpr ⟨by simp [needsTouch, ty], fun gap => some' ⟨gap, ty⟩⟩
    have good := touched need
    cases t : c.touch with
    | none => rw [t] at good; simp [touchProblem] at good
    | some t => simp only [need, ite_true]; exact highest_from _ _

/-! ## The answer -/

/-- What a submit has passed when it reaches the caps with the value `qty * p`. -/
structure Priced (c : Case) (p : Int) : Prop where
  priced : ¬(c.type = .limit ∧ c.limit = none)
  some' : ¬(NoData c ∧ c.type = .market)
  touched : asks c = true → touchProblem c.touch c.now = none
  price : trustedPrice c (read c) = some p
  exact : fits (c.qty * p) = true

theorem Priced.trusted {c : Case} {p : Int} (h : Priced c p) : Trusted c p := by
  refine trusted_of h.priced h.some' (fun need none' => ?_) h.price
  have := h.touched need
  rw [none'] at this
  simp [touchProblem] at this

/-- Where an answer comes from. -/
theorem submit_from (c : Case) :
    ((c.type = .limit ∧ c.limit = none) ∧ submit c = .refused .constraints) ∨
    ((NoData c ∧ c.type = .market) ∧ submit c = .refused .noMarketData) ∨
    (¬(NoData c ∧ c.type = .market) ∧ (asks c = true → touchProblem c.touch c.now = none) ∧
      (submit c = .refused .constraints ∨ submit c = .refused .inexact)) ∨
    (asks c = true ∧ ¬(c.type = .limit ∧ c.limit = none) ∧
      ∃ why, touchProblem c.touch c.now = some why ∧ submit c = .refused why) ∨
    (∃ p, Priced c p ∧ submit c = match checkCaps c (c.qty * p) with
      | some why => .refused why
      | none => if c.again then .held else .sent (c.qty * p)) := by
  by_cases priced : c.type = .limit ∧ c.limit = none
  · exact .inl ⟨priced, by unfold submit; rw [ite_eq_left priced]⟩
  by_cases some' : NoData c ∧ c.type = .market
  · refine .inr (.inl ⟨some', ?_⟩)
    unfold submit; rw [ite_eq_right priced, ite_eq_left ⟨no_data.mpr some'.1, some'.2⟩]
  · have start : submit c = submit c := rfl
    conv at start => rhs; unfold submit; rw [ite_eq_right priced, ite_eq_right (fun h => some' ⟨no_data.mp h.1, h.2⟩)]
    simp only at start
    cases problem : (if asks c then touchProblem c.touch c.now else none) with
    | some why =>
      by_cases need : asks c = true
      · rw [ite_eq_left need] at problem
        refine .inr (.inr (.inr (.inl ⟨need, priced, why, problem, ?_⟩)))
        rw [start, ite_eq_left need, problem]
      · rw [ite_eq_right need] at problem; cases problem
    | none =>
      rw [problem] at start
      have touched : asks c = true → touchProblem c.touch c.now = none := by
        intro need; rwa [ite_eq_left need] at problem
      obtain ⟨p, price⟩ := price_some priced some' touched
      have price' := price
      unfold read at price'
      simp only [price'] at start
      by_cases exact' : fits (c.qty * p) = true
      · rw [ite_eq_right (by simp [exact'])] at start
        split at start
        · exact .inr (.inr (.inl ⟨some', touched, .inl start⟩))
        · exact .inr (.inr (.inr (.inr ⟨p, ⟨priced, some', touched, price, exact'⟩, start⟩)))
      · rw [ite_eq_left exact'] at start
        exact .inr (.inr (.inl ⟨some', touched, .inr start⟩))

theorem sent_from {c : Case} {v : Int} (h : submit c = .sent v) :
    ∃ p, Priced c p ∧ v = c.qty * p ∧ c.again = false ∧ checkCaps c (c.qty * p) = none := by
  rcases submit_from c with ⟨_, e⟩ | ⟨_, e⟩ | ⟨_, _, e | e⟩ | ⟨_, _, w, _, e⟩ | ⟨p, ok, e⟩
  · rw [e] at h; cases h
  · rw [e] at h; cases h
  · rw [e] at h; cases h
  · rw [e] at h; cases h
  · rw [e] at h; cases h
  · rw [e] at h
    cases caps : checkCaps c (c.qty * p) with
    | some w => rw [caps] at h; cases h
    | none =>
      rw [caps] at h
      cases a : c.again with
      | true => simp [a] at h
      | false => simp [a] at h; exact ⟨p, ok, h.symm, rfl, caps⟩

/-- The words of `checkCaps`. -/
def ofCaps (w : Why) : Prop := w = .orderValue ∨ w = .ordersPerDay ∨ w = .noValue ∨ w = .notionalPerDay

theorem touch_words {t : Option Touch} {now : Int} {w : Why} (h : touchProblem t now = some w) :
    w = .missing ∨ w = .symbol ∨ w = .inverted ∨ w = .stale := by
  unfold touchProblem at h
  split at h
  · cases h; simp
  · split at h; · cases h; simp
    split at h; · cases h; simp
    split at h
    · cases h; simp
    · cases h

theorem refused_from {c : Case} {w : Why} (word : ofCaps w) (h : submit c = .refused w) :
    ∃ p, Priced c p ∧ checkCaps c (c.qty * p) = some w := by
  rcases submit_from c with ⟨_, e⟩ | ⟨_, e⟩ | ⟨_, _, e | e⟩ | ⟨_, _, w', touch, e⟩ | ⟨p, ok, e⟩
  · rw [e] at h; cases h; simp [ofCaps] at word
  · rw [e] at h; cases h; simp [ofCaps] at word
  · rw [e] at h; cases h; simp [ofCaps] at word
  · rw [e] at h; cases h; simp [ofCaps] at word
  · rw [e] at h; cases h
    rcases touch_words touch with rfl | rfl | rfl | rfl <;> simp [ofCaps] at word
  · rw [e] at h
    cases caps : checkCaps c (c.qty * p) with
    | some w' => rw [caps] at h; cases h; exact ⟨p, ok, caps⟩
    | none => rw [caps] at h; cases a : c.again <;> simp [a] at h

/-! ## The caps -/

theorem day_none {c : Case} {value sent cap : Int} (is : c.maxDay = some cap) (h : checkDay c value sent = none) :
    (sendsToday c).any (·.value.isNone) = false ∧
    fits (sent + (if c.again then 0 else value)) = true ∧ sent + (if c.again then 0 else value) ≤ cap := by
  unfold checkDay at h
  rw [is] at h
  simp only at h
  generalize sent + (if c.again then 0 else value) = total at *
  split at h; · cases h
  split at h; · cases h
  split at h
  · rename_i a b d; exact ⟨by simpa using a, by simpa using (not_or.mp b).1, d⟩
  · cases h

theorem day_words {c : Case} {value sent : Int} {w : Why} (h : checkDay c value sent = some w) :
    (w = .noValue ∧ (sendsToday c).any (·.value.isNone) = true) ∨ w = .inexact ∨
    (w = .notionalPerDay ∧ (sendsToday c).any (·.value.isNone) = false ∧
      ∃ cap, c.maxDay = some cap ∧ cap < sent + (if c.again then 0 else value)) := by
  unfold checkDay at h
  simp only at h
  generalize sent + (if c.again then 0 else value) = total at *
  split at h; · cases h
  rename_i cap is
  split at h; · cases h; rename_i a; exact .inl ⟨rfl, a⟩
  rename_i a
  split at h; · cases h; exact .inr (.inl rfl)
  split at h
  · cases h
  · cases h; exact .inr (.inr ⟨rfl, by simpa using a, cap, is, by omega⟩)

/-- What `checkCaps` found when it refuses nothing. -/
theorem caps_none {c : Case} {value : Int} (h : checkCaps c value = none) :
    value ≤ c.maxOrder ∧
    (∀ most, c.maxCount = some most → ((sendsToday c).length : Int) + (if c.again then 0 else 1) ≤ most) ∧
    checkDay c value ((sendsToday c).filterMap (·.value)).sum = none := by
  unfold checkCaps at h
  split at h; · cases h
  split at h; · cases h
  rename_i _ order
  split at h; · cases h
  rename_i total sum
  have eq := exactSum_eq _ _ _ sum
  rw [Int.zero_add] at eq
  subst eq
  simp only at h
  generalize ((sendsToday c).length : Int) + (if c.again then 0 else 1) = count at *
  refine ⟨by omega, ?_⟩
  split at h
  · rename_i none'; exact ⟨by simp [none'], h⟩
  · rename_i most is
    split at h
    · rename_i few; exact ⟨by intro m e; rw [is] at e; cases e; exact few, h⟩
    · cases h

theorem caps_words {c : Case} {value : Int} {w : Why} (h : checkCaps c value = some w) :
    w = .inexact ∨ (w = .orderValue ∧ c.maxOrder < value) ∨
    (w = .ordersPerDay ∧ ∃ most, c.maxCount = some most ∧
      most < ((sendsToday c).length : Int) + (if c.again then 0 else 1)) ∨
    checkDay c value ((sendsToday c).filterMap (·.value)).sum = some w := by
  unfold checkCaps at h
  split at h; · cases h; exact .inl rfl
  split at h; · cases h; exact .inr (.inl ⟨rfl, by omega⟩)
  split at h; · cases h; exact .inl rfl
  rename_i total sum
  have eq := exactSum_eq _ _ _ sum
  rw [Int.zero_add] at eq
  subst eq
  simp only at h
  generalize ((sendsToday c).length : Int) + (if c.again then 0 else 1) = count at *
  split at h
  · exact .inr (.inr (.inr h))
  · rename_i most is
    split at h
    · exact .inr (.inr (.inr h))
    · cases h; exact .inr (.inr (.inl ⟨rfl, most, is, by omega⟩))

/-! ## The rules -/

theorem cap_r1 : CAP_R1.Always := by
  intro c _ most n is number
  have length : (sendsToday c).length = n := counted number
  constructor
  · rintro ⟨v, sent⟩
    obtain ⟨p, _, _, again, caps⟩ := sent_from sent
    have := (caps_none caps).2.1 most is
    simp only [again, length] at this; simpa using this
  · intro refused
    obtain ⟨p, _, caps⟩ := refused_from (by simp [ofCaps]) refused
    rcases caps_words caps with e | ⟨e, _⟩ | ⟨_, m, e, more⟩ | e
    · cases e
    · cases e
    · rw [is] at e; cases e; rwa [length] at more
    · rcases day_words e with ⟨e, _⟩ | e | ⟨e, _⟩ <;> cases e
theorem cap_r1_reached : CAP_R1.Reached :=
  ⟨⟨.buy, .limit, 1, some 1, none, none, 0, 1, some 3, none, [], false, false, false⟩, 3, rfl⟩

theorem cap_r2 : CAP_R2.Always := by
  rintro c ⟨sound, _⟩ cap is
  refine ⟨fun v sent => ?_, fun refused => ?_, fun refused => ?_⟩
  · obtain ⟨p, _, rfl, again, caps⟩ := sent_from sent
    obtain ⟨known, fit, low⟩ := day_none is (caps_none caps).2.2
    refine ⟨_, worth_of c.now c.sends known, ?_⟩
    simp only [again] at fit low
    simp only [fits, decide_eq_true_eq] at fit
    change ((sendsToday c).filterMap (·.value)).sum + _ ≤ cap ∧ ((sendsToday c).filterMap (·.value)).sum + _ < _
    simp only [Bool.false_eq_true, ite_false] at fit low
    exact ⟨low, by omega⟩
  · obtain ⟨p, _, caps⟩ := refused_from (by simp [ofCaps]) refused
    rcases caps_words caps with e | ⟨e, _⟩ | ⟨e, _⟩ | e
    · cases e
    · cases e
    · cases e
    · rcases day_words e with ⟨_, any⟩ | e | ⟨e, _⟩
      · rintro ⟨total, worth'⟩
        have := (worth worth').1
        unfold sendsToday at any
        rw [this] at any; cases any
      · cases e
      · cases e
  · obtain ⟨p, ok, caps⟩ := refused_from (by simp [ofCaps]) refused
    rcases caps_words caps with e | ⟨e, _⟩ | ⟨e, _⟩ | e
    · cases e
    · cases e
    · cases e
    · rcases day_words e with ⟨e, _⟩ | e | ⟨_, known, cap', is', more⟩
      · cases e
      · cases e
      · rw [is] at is'; cases is'
        exact ⟨_, p, worth_of c.now c.sends known, ok.trusted, more⟩
theorem cap_r2_reached : CAP_R2.Reached :=
  ⟨⟨.buy, .limit, 1, some 1, none, none, 0, 1, none, some 3, [], false, false, false⟩, by simp [CAP_R2, Sound]⟩

theorem worth_nonneg {now : Int} {sends : List Send} {total : Int} (h : Worth now sends total)
    (sound : ∀ s ∈ sends, ∀ v : Int, s.value = some v → 0 ≤ v) : 0 ≤ total := by
  induction h with
  | nil => omega
  | today _ v _ ih =>
    have a := sound _ (by simp) _ v
    have b := ih fun s hs => sound s (by simp [hs])
    omega
  | other _ _ ih => exact ih fun s hs => sound s (by simp [hs])

theorem trusted_positive {c : Case} {p : Int} (h : Trusted c p) (l : c.type = .limit → ∃ l, c.limit = some l ∧ 0 < l)
    (u : ¬(c.type = .limit ∧ (c.side = .buy ∨ NoData c)) → Usable c) : 0 < p := by
  rcases h with ⟨ty, _, e⟩ | ⟨_, ty, _, x, t, e, _, big⟩ | ⟨_, ty, _, t, e, big⟩ | ⟨_, ty, _, t, e, big⟩
  · obtain ⟨x, e', pos⟩ := l ty; rw [e] at e'; cases e'; exact pos
  · obtain ⟨y, e', pos⟩ := l ty; rw [e] at e'; cases e'; have := big.1; omega
  all_goals
    obtain ⟨t', e', _, b, a, _⟩ := u (by simp [ty])
    rw [e] at e'; cases e'; have := big.1; omega

theorem inside_sent {c : Case} {p total : Int} {n : Nat} (h : Inside c p total n) : submit c = .sent (c.qty * p) := by
  obtain ⟨trusted, usable, again, sound, qty, limit, market, order, most, number, few, worth', small, day⟩ := h
  have pos := trusted_positive trusted limit usable
  have value0 : 0 < c.qty * p := Int.mul_pos qty pos
  have total0 := worth_nonneg worth' sound
  have length : (sendsToday c).length = n := counted number
  obtain ⟨known, sum⟩ := worth worth'
  have values : ∀ v ∈ (sendsToday c).filterMap (·.value), 0 ≤ v := by
    intro v hv
    obtain ⟨s, hs, e⟩ := List.mem_filterMap.mp hv
    exact sound s (List.mem_filter.mp hs).1 v e
  have eq : exactSum 0 ((sendsToday c).filterMap (·.value)) = some total := by
    have := exactSum_some _ 0 values (by omega) (by unfold sendsToday; rw [sum]; omega)
    rw [this]; unfold sendsToday; rw [sum, Int.zero_add]
  have caps : checkCaps c (c.qty * p) = none := by
    unfold checkCaps
    rw [ite_eq_right (by simp only [fits, decide_eq_true_eq, Classical.not_not]; omega),
      ite_eq_right (by omega), eq]
    have last : checkDay c (c.qty * p) total = none := by
      unfold checkDay
      cases is : c.maxDay with
      | none => rfl
      | some cap =>
        have := day cap is
        simp only [again, Bool.false_eq_true, ite_false]
        rw [ite_eq_right (by unfold sendsToday; simp [known]),
          ite_eq_right (by simp only [fits, decide_eq_true_eq]; omega), ite_eq_left (by omega)]
    simp only [last, length, again, Bool.false_eq_true, ite_false]
    cases is : c.maxCount with
    | none => rfl
    | some m => have := few m is; simp only; rw [ite_eq_left (by omega)]
  have fit : fits (c.qty * p) = true := by simp only [fits, decide_eq_true_eq]; omega
  have good : asks c = true → touchProblem c.touch c.now = none := by
    intro need; apply usable_of.mpr; apply usable
    obtain ⟨need, gap⟩ := asks_of.mp need
    rintro ⟨a, b | b⟩
    · simp [needsTouch, a, b] at need
    · exact gap b
  have some' : ¬(NoData c ∧ c.type = .market) := by
    rintro ⟨gap, ty⟩; simp [Trusted, gap, ty] at trusted
  have priced : ¬(c.type = .limit ∧ c.limit = none) := by
    rintro ⟨a, b⟩; obtain ⟨l, e, _⟩ := limit a; rw [b] at e; cases e
  have clean : ¬(c.qty ≤ 0 ∨ c.limit.any (· ≤ 0) = true ∨ (c.type = .market ∧ c.limit.isSome = true)) := by
    rintro (h | h | ⟨h, h'⟩)
    · omega
    · cases ty : c.type with
      | market => simp [market ty] at h
      | limit => obtain ⟨l, e, _⟩ := limit ty; simp [e] at h; omega
    · simp [market h] at h'
  have problem : (if asks c then touchProblem c.touch c.now else none) = none := by
    split
    · rename_i need; exact good need
    · rfl
  have price : trustedPrice c (read c) = some p := by
    obtain ⟨q, e⟩ := price_some priced some' good
    have : Trusted c q := trusted_of priced some' (fun need none' => by
      have := good need; rw [none'] at this; simp [touchProblem] at this) e
    rw [e, trusted_unique this trusted]
  unfold submit
  rw [ite_eq_right priced, ite_eq_right (fun h => some' ⟨no_data.mp h.1, h.2⟩)]
  simp only [problem]
  unfold read at price
  simp only [price]
  rw [ite_eq_right (by simp [fit]), ite_eq_right clean, caps]
  simp [again]

theorem cap_r3 : CAP_R3.Always := by
  intro c _
  refine ⟨fun v sent => ?_, fun refused => ?_, fun p total n inside => inside_sent inside⟩
  · obtain ⟨p, ok, rfl, _, caps⟩ := sent_from sent
    exact ⟨(caps_none caps).1, p, ok.trusted, rfl⟩
  · obtain ⟨p, ok, caps⟩ := refused_from (by simp [ofCaps]) refused
    rcases caps_words caps with e | ⟨_, more⟩ | ⟨e, _⟩ | e
    · cases e
    · exact ⟨p, ok.trusted, more⟩
    · cases e
    · rcases day_words e with ⟨e, _⟩ | e | ⟨e, _⟩ <;> cases e
theorem cap_r3_reached : CAP_R3.Reached :=
  ⟨⟨.buy, .limit, 1, some 1, none, none, 0, 1, none, none, [], false, false, false⟩, trivial⟩

theorem val_r1 : VAL_R1.Always := by
  rintro c ⟨order, limit⟩
  have need : needsTouch c = true := by
    unfold needsTouch
    cases ty : c.type <;> cases sd : c.side <;> simp_all
  simp only [VAL_R1, ← usable_of]
  rcases submit_from c with ⟨⟨a, b⟩, _⟩ | ⟨some', e⟩ | ⟨some', good, e⟩ | ⟨asked, _, w, bad, e⟩ | ⟨p, ok, e⟩
  · exact absurd b (limit a)
  · rw [e]; simp [some'.1, some'.2]
  · have fine : ¬(¬NoData c ∧ ¬touchProblem c.touch c.now = none) := fun ⟨gap, bad⟩ => bad (good (asks_of.mpr ⟨need, gap⟩))
    rcases e with e | e <;> rw [e] <;> simp [some'] <;> simpa using fine
  · have gap := (asks_of.mp asked).2
    rw [e, bad]
    rcases touch_words bad with rfl | rfl | rfl | rfl <;> simp [gap]
  · have fine : ¬(¬NoData c ∧ ¬touchProblem c.touch c.now = none) :=
      fun ⟨gap, bad⟩ => bad (ok.touched (asks_of.mpr ⟨need, gap⟩))
    have some' := ok.some'
    rw [e]
    cases caps : checkCaps c (c.qty * p) with
    | none => cases c.again <;> simp [some'] <;> simpa using fine
    | some w =>
      rcases caps_words caps with rfl | ⟨rfl, _⟩ | ⟨rfl, _⟩ | e
      · simp [some']; simpa using fine
      · simp [some']; simpa using fine
      · simp [some']; simpa using fine
      · rcases day_words e with ⟨rfl, _⟩ | rfl | ⟨rfl, _⟩ <;> simp [some'] <;> simpa using fine
theorem val_r1_reached : VAL_R1.Reached :=
  ⟨⟨.sell, .market, 1, none, none, none, 0, 1, none, none, [], false, false, false⟩, by simp [VAL_R1]⟩

end Caps
