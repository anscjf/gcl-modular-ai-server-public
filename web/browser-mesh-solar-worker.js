import {calculateSolar} from './browser-solar-kernel.js';
self.onmessage=event=>{try{const result=calculateSolar(event.data,{progress:data=>self.postMessage({type:'progress',data})});self.postMessage({type:'result',result});}catch(error){self.postMessage({type:'error',error:error.message});}};
