import { useNavigate } from "react-router-dom";
import { NavLink } from "../../design/primitives/navlink";

/** Opens Orders on one order: the only place that says what became of it. */
export function OrdersLink({ label, account, clientOrderId }: { label: string; account: string; clientOrderId: string }) {
  const navigate = useNavigate();
  const href = `/trading/orders?account=${encodeURIComponent(account)}&symbol=${encodeURIComponent(clientOrderId)}`;
  return (
    <NavLink className="text-accent underline" href={href} onPress={() => navigate(href)}>
      {label}
    </NavLink>
  );
}
