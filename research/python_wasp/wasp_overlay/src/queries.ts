import { readFile, stat } from "node:fs/promises";
import { isAbsolute } from "node:path";
import type { GetPreview, GetHybridStatus } from "wasp/server/operations";
type Event={exchange:string;symbol:string;status:string;source?:string;age_ms?:number;compute_ms?:number;reason?:string;snapshot?:{close:number}};
type HybridStatus={schema:string;status:string;primary:string;signalAvailable:boolean;cycle?:number;cutoff_ms?:number;counts:Record<string,number>;events:Event[];resources?:Record<string,number>;ws?:{counts:Record<string,number>}};
async function readLocal(name:string, max:number){
  const path=process.env[name];if(!path||!isAbsolute(path))throw new Error("Snapshot path not configured");
  const info=await stat(path);if(!info.isFile()||info.size>max)throw new Error("Invalid snapshot");
  const raw=await readFile(path,"utf8");if(raw.length>max)throw new Error("Invalid snapshot");return JSON.parse(raw);
}
export const getPreview: GetPreview<void, unknown> = async () => {
  const d=await readLocal("SCANNER_WASP_PREVIEW",128000);
  if(d.schema!=="python-wasp-preview-v1"||d.signalAvailable!==false)throw new Error("Invalid preview");return d;
};
export const getHybridStatus: GetHybridStatus<void,HybridStatus> = async () => {
  const d=await readLocal("SCANNER_WASP_V2",4000000);
  if(d.schema!=="hybrid-v2-status"||d.signalAvailable!==false||!Array.isArray(d.events)||d.events.length>28)throw new Error("Invalid status");
  return d as HybridStatus;
};
