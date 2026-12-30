import { Notice, Stack, Text } from "../../design/primitives";
import { OrdersLink } from "./OrdersLink";

export interface IdUsedProps {
  /** The answer to the order of this id never arrived: it may be at the venue. */
  lost: boolean;
  account: string;
  clientOrderId: string;
  onAnother: () => void;
}

/** The service has used this id for another order. The ticket takes no new id by itself: a person asks for it here. */
export function IdUsed({ lost, account, clientOrderId, onAnother }: IdUsedProps) {
  return (
    <Notice tone="warning" title="This order id is already used" action={{ label: "New order", onPress: onAnother }}>
      <Stack gap={1}>
        {lost ? <Text>Look at Orders first: the order sent under this id may be at the venue.</Text> : null}
        {lost ? <OrdersLink label="Open it in Orders" account={account} clientOrderId={clientOrderId} /> : null}
        <Text>One id sends one order. New order keeps these values and takes the next id.</Text>
      </Stack>
    </Notice>
  );
}
