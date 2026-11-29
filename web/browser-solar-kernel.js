// Metre-space, two-sided triangles and an axis-aligned BVH. No display/camera state.
export const METHOD='browser-opaque-bvh-direct-solar-v1';
const dot=(a,b)=>a[0]*b[0]+a[1]*b[1]+a[2]*b[2];
const sub=(a,b)=>a.map((v,i)=>v-b[i]);
const cross=(a,b)=>[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];
export function rayTriangle(origin,direction,t,epsilon=1e-8){
 const ax=t[3]-t[0],ay=t[4]-t[1],az=t[5]-t[2],bx=t[6]-t[0],by=t[7]-t[1],bz=t[8]-t[2];
 const hx=direction[1]*bz-direction[2]*by,hy=direction[2]*bx-direction[0]*bz,hz=direction[0]*by-direction[1]*bx,det=ax*hx+ay*hy+az*hz;if(Math.abs(det)<epsilon)return false;
 const inv=1/det,sx=origin[0]-t[0],sy=origin[1]-t[1],sz=origin[2]-t[2],u=(sx*hx+sy*hy+sz*hz)*inv;if(u< -epsilon||u>1+epsilon)return false;
 const qx=sy*az-sz*ay,qy=sz*ax-sx*az,qz=sx*ay-sy*ax,v=(direction[0]*qx+direction[1]*qy+direction[2]*qz)*inv;
 return v>=-epsilon&&u+v<=1+epsilon&&(bx*qx+by*qy+bz*qz)*inv>epsilon;
}
export function buildBVH(flat){
 if(flat.length%9||flat.length/9>400000)throw Error('해석 삼각형 한도 초과');
 const triangles=Array.from({length:flat.length/9},(_,i)=>Array.from(flat.slice(i*9,i*9+9)));
 function node(ids){
  const lo=[Infinity,Infinity,Infinity],hi=[-Infinity,-Infinity,-Infinity];for(const id of ids)for(let j=0;j<9;j++){const k=j%3;lo[k]=Math.min(lo[k],triangles[id][j]);hi[k]=Math.max(hi[k],triangles[id][j]);}
  if(ids.length<=8)return{lo,hi,ids};const span=hi.map((v,i)=>v-lo[i]),axis=span.indexOf(Math.max(...span));ids.sort((a,b)=>(triangles[a][axis]+triangles[a][axis+3]+triangles[a][axis+6])-(triangles[b][axis]+triangles[b][axis+3]+triangles[b][axis+6]));const mid=ids.length>>1;return{lo,hi,left:node(ids.slice(0,mid)),right:node(ids.slice(mid))};
 }
 return{triangles,root:triangles.length?node(triangles.map((_,i)=>i)):null};
}
function boxHit(o,d,node){let min=0,max=Infinity;for(let i=0;i<3;i++){if(Math.abs(d[i])<1e-12){if(o[i]<node.lo[i]||o[i]>node.hi[i])return false;continue;}let a=(node.lo[i]-o[i])/d[i],b=(node.hi[i]-o[i])/d[i];if(a>b)[a,b]=[b,a];min=Math.max(min,a);max=Math.min(max,b);if(max<min)return false;}return true;}
export function blocked(bvh,origin,direction){const stack=bvh.root?[bvh.root]:[];while(stack.length){const node=stack.pop();if(!boxHit(origin,direction,node))continue;if(node.ids){for(const i of node.ids)if(rayTriangle(origin,direction,bvh.triangles[i]))return true;}else stack.push(node.left,node.right);}return false;}
export function calculateSolar({triangles,windows,weather,grid_n},{progress=()=>{},now=()=>performance.now(),timeLimitMs=115000}={}){
 const start=now();if(![4,6,12].includes(grid_n)||!windows.length||windows.length>128||weather.dni.length!==8760||weather.sun_vectors.length!==8760||weather.months.length!==8760)throw Error('일사 해석 입력 형식 오류');
 const bvh=buildBVH(triangles),keys=['incident_direct_kwh','blocked_direct_kwh','arriving_direct_kwh'];
 const total=keys.map(()=>new Float64Array(8760)),rows=[];let rays=0;
 for(let wi=0;wi<windows.length;wi++){
  const window=windows[wi],monthly=Array.from({length:12},(_,i)=>({month:i+1,...Object.fromEntries(keys.map(k=>[k,0]))}));
  if(window.samples.length!==grid_n*grid_n||window.area_m2<=0)throw Error('창면 격자 오류');
  for(let h=0;h<8760;h++){
   if(h%128===0&&now()-start>timeLimitMs)throw Error('기기 계산 시간 한도 · 창면 격자 4로 재시도 필요');
   const sun=weather.sun_vectors[h],cosine=sun[2]>0?Math.max(0,dot(window.normal,sun)):0,incident=weather.dni[h]*cosine*window.area_m2/1000;
   if(!incident)continue;let hits=0;for(const p of window.samples){rays++;if(blocked(bvh,p,sun))hits++;}
   const shaded=incident*(hits/window.samples.length),values=[incident,shaded,incident-shaded],month=weather.months[h]-1;
   for(let k=0;k<3;k++){total[k][h]+=values[k];monthly[month][keys[k]]+=values[k];}
  }
  const {samples,...metadata}=window;rows.push({...metadata,monthly,sample_count:samples.length});progress({completed_windows:wi+1,total_windows:windows.length,elapsed_seconds:(now()-start)/1000});
 }
 const monthly=Array.from({length:12},(_,i)=>({month:i+1,...Object.fromEntries(keys.map(k=>[k,rows.reduce((sum,w)=>sum+w.monthly[i][k],0)]))}));
 return{method:METHOD,status:'succeeded',grid_n,hours:8760,windows:rows,monthly,summary:{window_count:rows.length,window_area_m2:rows.reduce((s,w)=>s+w.area_m2,0),...Object.fromEntries(keys.map(k=>[k,monthly.reduce((s,m)=>s+m[k],0)]))},hourly:Object.fromEntries(keys.map((k,i)=>[k,Array.from(total[i])])),verification:{mode:'browser-computed',independently_verified:false,checked_rays:rays,mismatches:null},geometry:{triangle_count:bvh.triangles.length},elapsed_seconds:(now()-start)/1000};
}
