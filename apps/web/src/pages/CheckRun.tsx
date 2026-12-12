import { useSearchParams } from "react-router";
import { MissingRun } from "./MissingRun";
import { NewRun } from "./NewRun";

/** The one-by-one page. `run=new` is the captures nobody checked; the default is the fronts with no close-or-far answer. */
export function CheckRun() {
  const [params] = useSearchParams();
  return params.get("run") === "new" ? <NewRun /> : <MissingRun />;
}
