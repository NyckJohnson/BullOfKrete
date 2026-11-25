import { CounterBoardView } from "./Modules/counter/Views/CounterBoardView";
import type { Services } from "./wiring";

/** The app shell: hands each screen its protocols. */
export function App({ services }: { readonly services: Services }) {
  return <CounterBoardView counter={services.counter} />;
}
