/** One public compute request per tab, matching the shared free server slot. */
export function createPublicRequestQueue(){
 let tail=Promise.resolve();
 return {run(task){const result=tail.then(task);tail=result.catch(()=>{});return result;}};
}
