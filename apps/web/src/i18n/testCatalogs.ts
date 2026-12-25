// Vitest setup: both catalogs are there at once, as if already loaded, so tests render text synchronously.
import {registerCatalog} from "./core";
import {en} from "./en";
import {nl} from "./nl";

registerCatalog("en", en);
registerCatalog("nl", nl);
