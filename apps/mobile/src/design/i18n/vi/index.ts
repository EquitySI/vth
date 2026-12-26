import { appchat } from "./appchat";
import { applists } from "./applists";
import { appops } from "./appops";
import { appsettings } from "./appsettings";
import { appshell } from "./appshell";
import { bots } from "./bots";
import { chat } from "./chat";
import { common } from "./common";
import { data } from "./data";
import { home } from "./home";
import { research } from "./research";
import { schedules } from "./schedules";
import { shell } from "./shell";
import { strategies } from "./strategies";
import { system } from "./system";
import { trading } from "./trading";

/** One file per area, so several people can fill the catalog without touching each other's lines. */
export const areas = { common, shell, home, trading, research, data, strategies, bots, chat, schedules, system, appshell, applists, appchat, appops, appsettings } as const;

export const vi: Readonly<Record<string, string>> = Object.assign({}, ...Object.values(areas));
