import type { RouteObject } from "react-router-dom";
import { Layout } from "../components/Layout";
import { alertsRoutes } from "./alerts";
import { alphasRoutes } from "./alphas";
import { botsRoutes } from "./bots";
import { chatRoutes } from "./chat";
import { datasetsRoutes } from "./datasets";
import { homeRoutes } from "./home";
import { profilesRoutes } from "./profiles";
import { redirectRoutes } from "./redirects";
import { researchRoutes } from "./research";
import { runsRoutes } from "./runs";
import { schedulesRoutes } from "./schedules";
import { strategiesRoutes } from "./strategies";
import { systemRoutes } from "./system";
import { tradingRoutes } from "./trading";

/** The routes of every area, in the order of the left bar and its tabs, then the old addresses. A package that builds an
 * area's screens edits its own file. */
export const areaRoutes: RouteObject[] = [
  ...homeRoutes,
  ...researchRoutes,
  ...alphasRoutes,
  ...runsRoutes,
  ...strategiesRoutes,
  ...datasetsRoutes,
  ...profilesRoutes,
  ...tradingRoutes,
  ...alertsRoutes,
  ...botsRoutes,
  ...schedulesRoutes,
  ...chatRoutes,
  ...systemRoutes,
  ...redirectRoutes,
];

/** The route table the app mounts: every area's routes inside the layout. */
export const appRoutes: RouteObject[] = [{ element: <Layout />, children: areaRoutes }];
