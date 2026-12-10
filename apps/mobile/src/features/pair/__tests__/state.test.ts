import { initialPair, pairReducer, type PairState } from "../state";

const FP = "0123456789abcdef".repeat(4);

const confirmed = (): PairState => {
  let state = initialPair("Phone");
  state = pairReducer(state, { type: "link", url: `vtpair://host:8765?name=pc&fp=${FP}` });
  state = pairReducer(state, { type: "code", text: "ABCDEFGH" });
  state = pairReducer(state, { type: "next" });
  return pairReducer(state, { type: "fp-confirm", checked: true });
};

describe("the comparison of the certificate fingerprint", () => {
  it("is ticked on the confirm step of an encrypted link", () => {
    const state = confirmed();
    expect(state.step).toBe("confirm");
    expect(state.target?.scheme).toBe("https");
    expect(state.fp_confirmed).toBe(true);
  });

  it("is asked again after a step back, a new address or a new link", () => {
    expect(pairReducer(confirmed(), { type: "back" }).fp_confirmed).toBe(false);
    expect(pairReducer(confirmed(), { type: "address", text: "10.0.0.5:8765" }).fp_confirmed).toBe(false);
    expect(pairReducer(confirmed(), { type: "link", url: `vtpair://other:8765?name=x&fp=${FP}` }).fp_confirmed).toBe(false);
  });

  it("is asked again for each time the address is confirmed", () => {
    const back = pairReducer(confirmed(), { type: "back" });
    expect(pairReducer(back, { type: "next" }).fp_confirmed).toBe(false);
  });

  it("cannot change while the request is on its way", () => {
    const pairing = pairReducer(confirmed(), { type: "pair" });
    expect(pairReducer(pairing, { type: "fp-confirm", checked: false }).fp_confirmed).toBe(true);
  });
});
