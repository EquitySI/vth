import type { RouteObject } from "react-router-dom";
import { Layout } from "../components/Layout";
import { alertsRoutes } from "./alerts";
import { alphasRoutes } from "./alphas";
import { botsRoutes } from "./bots";
import { chatRoutes } from "./chat";
import { datasetsRoutes } from "./datasets";
import { homeRoutes } from "./home";
import { paperRoutes } from "./paper";
import { profilesRoutes } from "./profiles";
import { runsRoutes } from "./runs";
import { schedulesRoutes } from "./schedules";
import { strategiesRoutes } from "./strategies";
import { systemRoutes } from "./system";
import { tradingRoutes } from "./trading";

/** The routes of every area, in the order of the sidebar. A package that builds an area's screens edits its own file. */
export const areaRoutes: RouteObject[] = [
  ...homeRoutes,
  ...alphasRoutes,
  ...runsRoutes,
  ...datasetsRoutes,
  ...profilesRoutes,
  ...strategiesRoutes,
  ...paperRoutes,
  ...tradingRoutes,
  ...alertsRoutes,
  ...botsRoutes,
  ...schedulesRoutes,
  ...chatRoutes,
  ...systemRoutes,
];

/** The route table the app mounts: every area's routes inside the layout. */
export const appRoutes: RouteObject[] = [{ element: <Layout />, children: areaRoutes }];
