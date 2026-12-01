import { app, page, query, route } from "@wasp.sh/spec";
import { MainPage } from "./src/MainPage" with { type: "ref" };
import { getPreview, getHybridStatus } from "./src/queries" with { type: "ref" };

export default app({
  name: "ScalpRadarResearch",
  wasp: { version: "^0.26" },
  title: "Scalp Radar - Research Preview",
  spec: [route("RootRoute", "/", page(MainPage)), query(getPreview), query(getHybridStatus)],
});
