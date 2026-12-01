// Compiled from kernels.c with clang 17: --target=wasm32 -O2 -fno-fast-math -ffp-contract=off -nostdlib -Wl,--no-entry -Wl,--export-memory -Wl,--strip-all
// Embedded to avoid requiring any compiler, npm package or Python on Windows.
const bytes=Buffer.from('AGFzbQEAAAABEANgAAF/YAJ/fwBgAn9/AXwDBwYAAAABAgIEBQFwAQEBBQMBAAQGCAF/AUGAiAwLB0AHBm1lbW9yeQIACWlucHV0X3B0cgAACm91dHB1dF9wdHIAAQhjYXBhY2l0eQACA2VtYQADA3JzaQAEA2F0cgAFCssKBggAQYCIgIAACwgAQYCIhoAACwUAQYAgC8kDAwF8BH8CfAJAAkAgAUEBTg0ARAAAAAAAAAAAIQIMAQsgAUEDcSEDAkACQCABQQRPDQBBACEERAAAAAAAAAAAIQIMAQsgAUH8////B3EhBUEAIQREAAAAAAAAAAAhAkGAiICAACEGA0AgAiAGKwMAoCAGQQhqKwMAoCAGQRBqKwMAoCAGQRhqKwMAoCECIAZBIGohBiAFIARBBGoiBEcNAAsLIANFDQAgBEEDdEGAiICAAGohBgNAIAIgBisDAKAhAiAGQQhqIQYgA0F/aiIDDQALCyABQQN0QfiHhoAAaiACIAG3oyICOQMAAkAgACABTA0ARAAAAAAAAPA/RAAAAAAAAABAIAFBAWq3oyIHoSEIAkACQCAAIAFrQQFxDQAgASEDDAELIAFBA3QiBkGAiIaAAGogCCACoiAHIAZBgIiAgABqKwMAoqAiAjkDACABQQFqIQMLIABBf2ogAUYNACADQQN0IQYgACADayEDA0AgBkGAiIaAAGogCCACoiAHIAZBgIiAgABqKwMAoqAiAjkDACAGQYiIhoAAaiAIIAKiIAcgBkGIiICAAGorAwCioCICOQMAIAZBEGohBiADQX5qIgMNAAsLC50FBgF/AnwCfwF8AX8DfEEBIQICQAJAIAFBAU4NAEQAAAAAAAAAACEDRAAAAAAAAAAAIQQMAQsgAUEBcSEFQQAhBkEAKwOAiICAACEHAkACQCABQQFHDQBEAAAAAAAAAAAhBEQAAAAAAAAAACEDDAELIAFB/v///wdxIQhBkIiAgAAhAkQAAAAAAAAAACEERAAAAAAAAAAAIQMDQCADIAJBeGorAwAiCSAHoSIHRAAAAAAAAACAIAdEAAAAAAAAAIBjG6EgAisDACIKIAmhIglEAAAAAAAAAIAgCUQAAAAAAAAAgGMboSEDIAQgB0QAAAAAAAAAACAHRAAAAAAAAAAAZBugIAlEAAAAAAAAAAAgCUQAAAAAAAAAAGQboCEEIAJBEGohAiAKIQcgCCAGQQJqIgZHDQALIAZBAWohAiAKIQcLIAVFDQAgAyACQQN0QYCIgIAAaisDACAHoSIHRAAAAAAAAACAIAdEAAAAAAAAAIBjG6EhAyAEIAdEAAAAAAAAAAAgB0QAAAAAAAAAAGQboCEECyADIAG3IgqjIQkgBCAKoyEDAkAgAUEBaiAATg0AIAFBA3QiCEGIiICAAGohAiABQX9zIABqIQYgAUF/archBCAIQYCIgIAAaisDACEHA0AgCSAEoiACKwMAIgsgB6EiB0QAAAAAAAAAgCAHRAAAAAAAAACAYxuhIAqjIQkgAyAEoiAHRAAAAAAAAAAAIAdEAAAAAAAAAABkG6AgCqMhAyACQQhqIQIgCyEHIAZBf2oiBg0ACwsCQCAJRAAAAAAAAAAAYg0ARAAAAAAAAFlARAAAAAAAAElAIANEAAAAAAAAAABkGw8LRAAAAAAAAFlARAAAAAAAAFlAIAMgCaNEAAAAAAAA8D+go6ELxgEDA3wCfwR8RAAAAAAAAAAAIQICQCAAQQJIDQAgAUF/archAyABtyEERAAAAAAAAAAAIQJBkIiAgAAhBUEBIQYDQCAFQQhqKwMAIgcgBUEQaisDACIIoSIJIAcgBSsDACIKoZkiByAIIAqhmSIIIAcgCGQbIgcgCSAHZBshBwJAAkAgBiABSg0AIAIgB6AhAiABIAZHDQEgAiAEoyECDAELIAIgA6IgB6AgBKMhAgsgBUEYaiEFIAAgBkEBaiIGRw0ACwsgAgs=','base64');
const e=new WebAssembly.Instance(new WebAssembly.Module(bytes),{}).exports;
const cap=e.capacity(), input=new Float64Array(e.memory.buffer,e.input_ptr(),cap*3), output=new Float64Array(e.memory.buffer,e.output_ptr(),cap);
export const WASM_ENGINE='wasm-f64-v1';
export const supported=(values,p)=>Number.isInteger(p)&&p>0&&values.length<=cap&&values.every(Number.isFinite);
export function wasmEma(values,p){
 if(!supported(values,p))throw Error('Unsupported WASM EMA input');
 const result=Array(values.length).fill(null);if(values.length<p)return result;
 input.set(values);e.ema(values.length,p);for(let i=p-1;i<values.length;i++)result[i]=output[i];return result;
}
export function wasmRsi(values,p=14){
 if(!supported(values,p))throw Error('Unsupported WASM RSI input');if(values.length<=p)return null;
 input.set(values);return e.rsi(values.length,p);
}
export function supportsAtr(rows,p){return Number.isInteger(p)&&p>0&&rows.length<=cap&&rows.every(r=>Number.isFinite(r.high)&&Number.isFinite(r.low)&&Number.isFinite(r.close));}
export function wasmAtr(rows,p=14){
 if(!supportsAtr(rows,p))throw Error('Unsupported WASM ATR input');if(rows.length<=p)return null;
 for(let i=0;i<rows.length;i++){input[3*i]=rows[i].high;input[3*i+1]=rows[i].low;input[3*i+2]=rows[i].close;}
 return e.atr(rows.length,p);
}
