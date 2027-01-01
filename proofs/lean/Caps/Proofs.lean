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

/-! ## An order of a run -/

/-- The cap is no part of what comes before the caps. -/
theorem Priced.any_cap {c : Case} {p : Int} (m : Int) (h : Priced { c with maxOrder := m } p) : Priced c p :=
  ⟨h.priced, h.some', h.touched, h.price, h.exact⟩

/-- A MARKET order that got as far as the caps has a price above 0. -/
theorem market_positive {c : Case} {p : Int} (ty : c.type = .market) (h : Priced c p) : 0 < p := by
  refine trusted_positive h.trusted (by simp [ty]) fun _ => usable_of.mp (h.touched (asks_of.mpr ⟨?_, ?_⟩))
  · simp [needsTouch, ty]
  · exact fun gap => h.some' ⟨gap, ty⟩

/-- Another cap changes only what the caps say. -/
theorem any_cap (c : Case) :
    (∃ w, w ≠ .orderValue ∧ ∀ m, submit { c with maxOrder := m } = .refused w) ∨
    (∃ p, Priced c p ∧ ∀ m, submit { c with maxOrder := m } =
      match checkCaps { c with maxOrder := m } (c.qty * p) with
      | some why => .refused why
      | none => if c.again then .held else .sent (c.qty * p)) := by
  have start : ∀ m, submit { c with maxOrder := m } =
      if c.type = .limit ∧ c.limit = none then .refused .constraints
      else if noData c = true ∧ c.type = .market then .refused .noMarketData
      else match (if asks c then touchProblem c.touch c.now else none) with
        | some why => .refused why
        | none => match trustedPrice c (read c) with
          | none => .refused .missing
          | some price =>
            if ¬ fits (c.qty * price) then .refused .inexact
            else if c.qty ≤ 0 ∨ c.limit.any (· ≤ 0) ∨ (c.type = .market ∧ c.limit.isSome) then .refused .constraints
            else match checkCaps { c with maxOrder := m } (c.qty * price) with
              | some why => .refused why
              | none => if c.again then .held else .sent (c.qty * price) := fun _ => rfl
  by_cases priced : c.type = .limit ∧ c.limit = none
  · exact .inl ⟨.constraints, by simp, fun m => by rw [start, ite_eq_left priced]⟩
  by_cases some' : NoData c ∧ c.type = .market
  · exact .inl ⟨.noMarketData, by simp, fun m => by
      rw [start, ite_eq_right priced, ite_eq_left ⟨no_data.mpr some'.1, some'.2⟩]⟩
  have next : ¬(noData c = true ∧ c.type = .market) := fun h => some' ⟨no_data.mp h.1, h.2⟩
  cases problem : (if asks c then touchProblem c.touch c.now else none) with
  | some why =>
    refine .inl ⟨why, ?_, fun m => by rw [start, ite_eq_right priced, ite_eq_right next, problem]⟩
    split at problem
    · rcases touch_words problem with rfl | rfl | rfl | rfl <;> simp
    · cases problem
  | none =>
    have touched : asks c = true → touchProblem c.touch c.now = none := by
      intro need; rwa [ite_eq_left need] at problem
    obtain ⟨p, price⟩ := price_some priced some' touched
    by_cases exact' : fits (c.qty * p) = true
    · by_cases bad : c.qty ≤ 0 ∨ c.limit.any (· ≤ 0) ∨ (c.type = .market ∧ c.limit.isSome)
      · exact .inl ⟨.constraints, by simp, fun m => by
          rw [start, ite_eq_right priced, ite_eq_right next, problem]
          simp only [price]
          rw [ite_eq_right (by simp [exact']), ite_eq_left bad]⟩
      · exact .inr ⟨p, ⟨priced, some', touched, price, exact'⟩, fun m => by
          rw [start, ite_eq_right priced, ite_eq_right next, problem]
          simp only [price]
          rw [ite_eq_right (by simp [exact']), ite_eq_right bad]⟩
    · exact .inl ⟨.inexact, by simp, fun m => by
        rw [start, ite_eq_right priced, ite_eq_right next, problem]
        simp only [price]
        rw [ite_eq_left exact']⟩

theorem order_value_from {c : Case} (h : submit c = .refused .orderValue) :
    ∃ p, Priced c p ∧ c.maxOrder < c.qty * p := by
  obtain ⟨p, ok, caps⟩ := refused_from (by simp [ofCaps]) h
  rcases caps_words caps with e | ⟨_, more⟩ | ⟨e, _⟩ | e
  · cases e
  · exact ⟨p, ok, more⟩
  · cases e
  · rcases day_words e with ⟨e, _⟩ | e | ⟨e, _⟩ <;> cases e

theorem over_from {c : Case} {own p : Int} (h : tryOnce c own = .over p) :
    own ≤ c.maxOrder ∧ Priced c p ∧ own < c.qty * p := by
  unfold tryOnce at h
  split at h
  · rename_i less
    split at h
    · rename_i e
      obtain ⟨q, ok, more⟩ := order_value_from e
      have ok := ok.any_cap
      have price := ok.price
      unfold read at price
      rw [price] at h
      simp only at h
      split at h
      · cases h
      · cases h; exact ⟨less, ok, more⟩
    · cases h
  · cases h

theorem ended_sent {c : Case} {own v : Int} (h : tryOnce c own = .ended (.sent v)) :
    v ≤ own ∧ v ≤ c.maxOrder ∧ ∃ p, Trusted c p ∧ v = c.qty * p := by
  unfold tryOnce at h
  split at h
  · rename_i less
    split at h
    · split at h
      · cases h
      · split at h <;> cases h
    · injection h with e
      obtain ⟨p, ok, rfl, _, caps⟩ := sent_from e
      have low : c.qty * p ≤ own := (caps_none caps).1
      exact ⟨low, Int.le_trans low less, p, ok.any_cap.trusted, rfl⟩
  · injection h with e
    obtain ⟨p, ok, rfl, _, caps⟩ := sent_from e
    have low := (caps_none caps).1
    exact ⟨by omega, low, p, ok.trusted, rfl⟩

theorem ended_value {c : Case} {own : Int} (h : tryOnce c own = .ended (.refused .orderValue)) :
    c.maxOrder < own ∧ ∃ p, Trusted c p ∧ c.maxOrder < c.qty * p := by
  unfold tryOnce at h
  split at h
  · split at h
    · split at h
      · cases h
      · rename_i price e
        split at h
        · rename_i why e'
          injection h with h; injection h with h; subst h
          obtain ⟨q, ok, more⟩ := order_value_from e'
          have same := ok.any_cap.price
          unfold read at same
          rw [e] at same; cases same
          exact absurd more (by simp)
        · cases h
    · rename_i other _
      injection h with e
      exact absurd e (by assumption)
  · injection h with e
    obtain ⟨p, ok, more⟩ := order_value_from e
    exact ⟨by omega, p, ok.trusted, more⟩

theorem try_inside {c : Case} {own p total : Int} {n : Nat} (h : Inside c p total n) (low : c.qty * p ≤ own) :
    tryOnce c own = .ended (.sent (c.qty * p)) := by
  unfold tryOnce
  split
  · rename_i less
    obtain ⟨a, b, r, s, q, l, m, _, big, rest⟩ := h
    have : Inside { c with maxOrder := own } p total n := ⟨a, b, r, s, q, l, m, low, Int.lt_of_le_of_lt less big, rest⟩
    rw [inside_sent this]
  · rw [inside_sent h]

theorem try_over {c : Case} {own p total : Int} {n : Nat} (h : Inside { c with maxOrder := c.qty * p } p total n)
    (less : own ≤ c.maxOrder) (more : own < c.qty * p) (pos : 0 < own) : tryOnce c own = .over p := by
  have sent := inside_sent h
  have fit : c.qty * p < 10 ^ 60 := h.2.2.2.2.2.2.2.2.1
  rcases any_cap c with ⟨w, _, all⟩ | ⟨q, ok, all⟩
  · rw [all] at sent; cases sent
  · have same : q = p := trusted_unique ok.trusted h.1
    subst same
    have price := ok.price
    unfold read at price
    have first : submit { c with maxOrder := own } = .refused .orderValue := by
      rw [all]
      unfold checkCaps
      dsimp only
      rw [ite_eq_right (by simp only [fits, decide_eq_true_eq, Classical.not_not]; omega), ite_eq_left (by omega)]
    unfold tryOnce
    rw [ite_eq_left less, first]
    simp only [price]
    rw [sent]

/-- The cut quantity is the largest whole number of steps. -/
theorem cut_largest {own p step : Int} (pos : 0 < p) (step0 : 0 < step) : Largest own p step (cut own p step) := by
  have unit : 0 < p * step := Int.mul_pos pos step0
  have parts := Int.mul_ediv_add_emod own (p * step)
  have low := Int.emod_nonneg own (by omega : p * step ≠ 0)
  have high := Int.emod_lt_of_pos own unit
  have value : cut own p step * p = p * step * (own / (p * step)) := by unfold cut; ac_rfl
  have one : step * p = p * step := Int.mul_comm _ _
  refine ⟨⟨_, rfl⟩, by omega, ?_⟩
  rw [Int.add_mul]; omega

theorem largest_unique {own p step a b : Int} (pos : 0 < p) (step0 : 0 < step) (ha : Largest own p step a)
    (hb : Largest own p step b) : a = b := by
  obtain ⟨⟨j, rfl⟩, a1, a2⟩ := ha; obtain ⟨⟨k, rfl⟩, b1, b2⟩ := hb
  have x : j * step < k * step + step := Int.lt_of_mul_lt_mul_right (by omega : _ * p < _ * p) (by omega)
  have y : k * step < j * step + step := Int.lt_of_mul_lt_mul_right (by omega : _ * p < _ * p) (by omega)
  have x' : j < k + 1 := Int.lt_of_mul_lt_mul_right (by rw [Int.add_mul]; omega : j * step < (k + 1) * step) (by omega)
  have y' : k < j + 1 := Int.lt_of_mul_lt_mul_right (by rw [Int.add_mul]; omega : k * step < (j + 1) * step) (by omega)
  rw [show j = k by omega]

/-- The two ways of a hand-over: one try, or a cut and a second one. -/
theorem hand_from (r : RunCase) :
    (∃ p, r.order.type = .market ∧ tryOnce r.order r.own = .over p ∧ handOver r =
      if cut r.own p r.step ≤ 0 then .rejected
      else ends (cut r.own p r.step) (tryOnce (Later r (cut r.own p r.step)) r.own)) ∨
    ((∀ p, r.order.type = .market → tryOnce r.order r.own ≠ .over p) ∧
      handOver r = ends r.order.qty (tryOnce r.order r.own)) := by
  unfold handOver
  cases ty : r.order.type <;> cases first : tryOnce r.order r.own
  · exact .inl ⟨_, rfl, rfl, rfl⟩
  · exact .inr ⟨by simp, rfl⟩
  · exact .inr ⟨by simp, rfl⟩
  · exact .inr ⟨by simp, rfl⟩

theorem ends_sent {n q v : Int} {t : Tried} (h : ends n t = .sent q v) : q = n ∧ t = .ended (.sent v) := by
  unfold ends at h; split at h <;> cases h; exact ⟨rfl, rfl⟩

theorem ends_rejected {n : Int} {t : Tried} (h : ends n t = .rejected) : ∃ p, t = .over p := by
  unfold ends at h; split at h <;> cases h; exact ⟨_, rfl⟩

theorem ends_refused {n : Int} {t : Tried} {w : Why} (h : ends n t = .refused w) : t = .ended (.refused w) := by
  unfold ends at h; split at h <;> cases h; rfl

theorem cut_less {own p step qty : Int} (pos : 0 < p) (step0 : 0 < step) (more : own < qty * p) :
    cut own p step < qty :=
  Int.lt_of_mul_lt_mul_right (Int.lt_of_le_of_lt (cut_largest pos step0).2.1 more) (by omega)

theorem cap_r5 : CAP_R5.Always := by
  intro r step0
  refine ⟨fun q v sent => ?_, fun rejected => ?_, fun refused => ?_, fun p total n inside low => ?_⟩
  · rcases hand_from r with ⟨p, ty, first, e⟩ | ⟨_, e⟩ <;> rw [e] at sent
    · split at sent
      · cases sent
      · obtain ⟨rfl, t⟩ := ends_sent sent
        obtain ⟨own, most, p', trusted, value⟩ := ended_sent t
        refine ⟨own, most, ?_⟩
        obtain ⟨_, ok, more⟩ := over_from first
        have := cut_less (market_positive ty ok) step0 more
        exact .inr ⟨ty, by omega, p', trusted, value⟩
    · obtain ⟨rfl, t⟩ := ends_sent sent
      obtain ⟨own, most, p, trusted, value⟩ := ended_sent t
      exact ⟨own, most, .inl ⟨rfl, p, trusted, value⟩⟩
  · rcases hand_from r with ⟨p, _, first, _⟩ | ⟨_, e⟩
    · obtain ⟨less, ok, more⟩ := over_from first
      exact ⟨less, p, ok.trusted, more⟩
    · rw [e] at rejected
      obtain ⟨p, first⟩ := ends_rejected rejected
      obtain ⟨less, ok, more⟩ := over_from first
      exact ⟨less, p, ok.trusted, more⟩
  · rcases hand_from r with ⟨p, _, first, e⟩ | ⟨_, e⟩ <;> rw [e] at refused
    · split at refused
      · cases refused
      · have := (ended_value (ends_refused refused)).1
        have less := (over_from first).1
        simp only [Later] at this; omega
    · exact ended_value (ends_refused refused)
  · have first := try_inside inside low
    rcases hand_from r with ⟨p, _, over, _⟩ | ⟨_, e⟩
    · rw [first] at over; cases over
    · rw [e, first]; rfl
theorem cap_r5_reached : CAP_R5.Reached :=
  ⟨⟨⟨.buy, .limit, 1, some 1, none, none, 0, 1, none, none, [], false, false, false⟩, 1, 1, none⟩, by simp [CAP_R5]⟩

theorem cap_r6 : CAP_R6.Always := by
  rintro r ⟨ty, own0, step0, less, _⟩ p trusted more
  refine ⟨fun q v sent => ?_, fun q p' total total' n n' q0 largest inside inside' low => ?_, fun rejected => ?_⟩
  · rcases hand_from r with ⟨p₁, _, first, e⟩ | ⟨_, e⟩ <;> rw [e] at sent
    · obtain ⟨_, ok, _⟩ := over_from first
      cases trusted_unique ok.trusted trusted
      have pos := market_positive ty ok
      split at sent
      · cases sent
      · obtain ⟨rfl, _⟩ := ends_sent sent
        exact ⟨by omega, cut_less pos step0 more, cut_largest pos step0⟩
    · obtain ⟨rfl, t⟩ := ends_sent sent
      obtain ⟨own, _, p₁, trusted', rfl⟩ := ended_sent t
      cases trusted_unique trusted' trusted
      omega
  · have first := try_over inside less more own0
    have pos := market_positive ty (over_from first).2.1
    rcases hand_from r with ⟨p₁, _, over, e⟩ | ⟨no, _⟩
    · rw [first] at over; cases over
      cases largest_unique pos step0 largest (cut_largest pos step0)
      rw [e, ite_eq_right (by omega), try_inside inside' low]; rfl
    · exact absurd first (no p ty)
  · rcases hand_from r with ⟨p₁, _, first, e⟩ | ⟨no, e⟩ <;> rw [e] at rejected
    · obtain ⟨_, ok, _⟩ := over_from first
      cases trusted_unique ok.trusted trusted
      have pos := market_positive ty ok
      have big := cut_largest (own := r.own) pos step0
      split at rejected
      · rename_i none'
        have : (cut r.own p r.step + r.step) * p ≤ r.step * p := Int.mul_le_mul_of_nonneg_right (by omega) (by omega)
        exact .inl (by have := big.2.2; omega)
      · obtain ⟨p', again⟩ := ends_rejected rejected
        obtain ⟨_, ok', more'⟩ := over_from again
        exact .inr ⟨_, p', by omega, big, ok'.trusted, more'⟩
    · obtain ⟨p₁, first⟩ := ends_rejected rejected
      exact absurd first (no p₁ ty)
theorem cap_r6_reached : CAP_R6.Reached :=
  ⟨⟨⟨.sell, .market, 100, none, none, some ⟨true, 1001, 1002, 0⟩, 0, 1000000, none, none, [], false, false, false⟩,
    100000, 1, some ⟨true, 1001, 1002, 0⟩⟩, rfl, by decide, by decide, by decide, 1001,
    .inr (.inr (.inr ⟨by simp [NoData], rfl, rfl, _, rfl, by simp [Larger]⟩)), by decide⟩

/-! ## An order of a run by an execution profile -/

/-- What needs the touch is what the rule names. -/
theorem asks_from {c : Case} (h : ¬(c.type = .limit ∧ (c.side = .buy ∨ NoData c))) (gap : ¬NoData c) : asks c = true := by
  refine asks_of.mpr ⟨?_, gap⟩
  cases ty : c.type with
  | market => simp [needsTouch, ty]
  | limit => cases sd : c.side with
    | sell => simp [needsTouch, sd]
    | buy => exact absurd ⟨ty, .inl sd⟩ h

theorem not_old {t : TightCase} (usable : Usable t.order) : tooOld t = false ↔ Fresh t := by
  obtain ⟨q, e, _, _, _, _, a, b⟩ := usable
  unfold tooOld Fresh maxAge
  cases age : t.age with
  | none => simp only [true_iff]; exact ⟨⟨q, e, by assumption, by assumption, by assumption, by assumption, a, b⟩, by simp⟩
  | some own =>
    simp only [e, decide_eq_false_iff_not, Int.not_lt]
    constructor
    · intro small
      refine ⟨⟨q, e, by assumption, by assumption, by assumption, by assumption, a, b⟩, ?_⟩
      intro x y ex ey; cases ex; cases ey; omega
    · rintro ⟨_, all⟩
      have := all own q rfl rfl; omega

/-- A larger cap refuses nothing that a smaller one let through, unless the difference has too many digits. -/
theorem larger_cap {c : Case} {own most value : Int} (less : own ≤ most)
    (h : checkCaps { c with maxOrder := own } value = none) :
    checkCaps { c with maxOrder := most } value = none ∨ checkCaps { c with maxOrder := most } value = some .inexact := by
  have low : value ≤ own := (caps_none h).1
  have small : fits (value - own) = true := by
    cases e : fits (value - own) with
    | true => rfl
    | false =>
      unfold checkCaps at h
      dsimp only at h
      rw [ite_eq_left (by simp [e])] at h
      cases h
  by_cases fit : fits (value - most) = true
  · left
    unfold checkCaps at h ⊢
    dsimp only at h ⊢
    have first : ¬¬value ≤ own := fun no => no low
    have second : ¬¬value ≤ most := fun no => no (Int.le_trans low less)
    rw [ite_eq_right (by simp [small]), ite_eq_right first] at h
    rw [ite_eq_right (by simp [fit]), ite_eq_right second]
    exact h
  · right
    unfold checkCaps
    dsimp only
    rw [ite_eq_left fit]

theorem sent_alone {c : Case} {own v : Int} (h : tryOnce c own = .ended (.sent v)) :
    submit c = .sent v ∨ submit c = .refused .inexact := by
  unfold tryOnce at h
  split at h
  · rename_i less
    have first : submit { c with maxOrder := own } = .sent v := by
      split at h
      · split at h
        · cases h
        · split at h <;> cases h
      · injection h
    rcases any_cap c with ⟨w, _, all⟩ | ⟨p, _, all⟩
    · rw [all] at first; cases first
    · rw [all] at first
      have same : submit c = _ := all c.maxOrder
      cases caps : checkCaps { c with maxOrder := own } (c.qty * p) with
      | some w => rw [caps] at first; cases first
      | none =>
        rw [caps] at first
        rcases larger_cap less caps with e | e
        · left; rw [same, e]; exact first
        · right; rw [same, e]
  · injection h with e; exact .inl e

theorem capped_sent {c : Case} {own : Option Int} {v : Int} (h : capped c own = .ended (.sent v)) :
    v ≤ c.maxOrder ∧ (∀ x, own = some x → v ≤ x) ∧ (∃ p, Priced c p) ∧
      (submit c = .sent v ∨ submit c = .refused .inexact) := by
  cases own with
  | none =>
    injection h with e
    obtain ⟨p, ok, rfl, _, caps⟩ := sent_from e
    exact ⟨(caps_none caps).1, by simp, ⟨p, ok⟩, .inl e⟩
  | some x =>
    obtain ⟨a, b, _⟩ := ended_sent h
    refine ⟨b, by intro y e; cases e; exact a, ?_, sent_alone h⟩
    change tryOnce c x = _ at h
    unfold tryOnce at h
    split at h
    · split at h
      · split at h
        · cases h
        · split at h <;> cases h
      · injection h with e
        obtain ⟨p, ok, _⟩ := sent_from e
        exact ⟨p, ok.any_cap⟩
    · injection h with e
      obtain ⟨p, ok, _⟩ := sent_from e
      exact ⟨p, ok⟩

theorem exp_r12 : EXP_R12.Always := by
  rintro t -
  refine ⟨fun v sent => ?_, fun p total n inside own fresh => ?_, fun own age => ?_⟩
  · unfold submitWith at sent
    split at sent
    · cases sent
    · rename_i young
      obtain ⟨a, b, ⟨p, ok⟩, d⟩ := capped_sent sent
      refine ⟨a, b, fun need => ?_, d⟩
      have gap : ¬NoData t.order := by
        intro gap
        cases ty : t.order.type with
        | market => exact ok.some' ⟨gap, ty⟩
        | limit => exact need ⟨ty, .inr gap⟩
      have touched := ok.touched (asks_from need gap)
      refine (not_old (usable_of.mp touched)).mp ?_
      cases old : tooOld t with
      | false => rfl
      | true => exact absurd ⟨ok.priced, asks_from need gap, touched, old⟩ young
  · have young : ¬(¬(t.order.type = .limit ∧ t.order.limit = none) ∧ asks t.order = true ∧
        touchProblem t.order.touch t.order.now = none ∧ tooOld t = true) := by
      rintro ⟨_, need, _, old⟩
      have need' : ¬(t.order.type = .limit ∧ (t.order.side = .buy ∨ NoData t.order)) := by
        obtain ⟨touch, gap⟩ := asks_of.mp need
        rintro ⟨ty, sd | gap'⟩
        · simp [needsTouch, ty, sd] at touch
        · exact gap gap'
      have f := fresh need'
      rw [(not_old f.1).mpr f] at old
      cases old
    unfold submitWith
    rw [ite_eq_right young]
    cases is : t.own with
    | none => unfold capped; dsimp only; rw [inside_sent inside]
    | some x => exact try_inside inside (own x is)
  · unfold submitWith
    rw [ite_eq_right (by simp [tooOld, age]), own]; rfl
theorem exp_r12_reached : EXP_R12.Reached :=
  ⟨⟨⟨.buy, .limit, 1, some 1, none, none, 0, 1, none, none, [], false, false, false⟩, none, none⟩, trivial⟩

end Caps
