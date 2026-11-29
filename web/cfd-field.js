export function fieldRange(values){let min=Infinity,max=-Infinity;for(const row of values)for(const v of row)if(Number.isFinite(v)){min=Math.min(min,v);max=Math.max(max,v);}return Number.isFinite(min)?{min,max}:{min:0,max:1};}
export function fieldColor(value,min,max){const t=Math.max(0,Math.min(1,(value-min)/(max-min||1)));const stops=[[32,59,111],[53,124,177],[119,187,194],[235,219,148],[205,96,63]];const x=t*4,i=Math.min(3,Math.floor(x)),q=x-i;return stops[i].map((v,k)=>Math.round(v+(stops[i+1][k]-v)*q));}
export function drawCFD(canvas,result,variable='speed_ratio',vectors=true){
 const values=result.fields[variable],{min,max}=fieldRange(values),nx=result.grid.nx,ny=result.grid.ny;
 const width=1120,height=Math.round(width*ny/nx);canvas.width=width;canvas.height=height+66;
 const ctx=canvas.getContext('2d'),image=ctx.createImageData(nx,ny);
 for(let y=0;y<ny;y++)for(let x=0;x<nx;x++){const index=((ny-1-y)*nx+x)*4;const color=result.fields.solid[y][x]?[54,64,76]:fieldColor(values[y][x],min,max);image.data.set([...color,255],index);}
 const buffer=document.createElement('canvas');buffer.width=nx;buffer.height=ny;buffer.getContext('2d').putImageData(image,0,0);ctx.imageSmoothingEnabled=false;ctx.drawImage(buffer,0,0,width,height);
 if(vectors){const stride=Math.max(4,Math.floor(nx/28));ctx.strokeStyle='#17283890';ctx.lineWidth=1.1;for(let y=stride;y<ny-stride;y+=stride)for(let x=stride;x<nx-stride;x+=stride){if(result.fields.solid[y][x])continue;const u=result.fields.u_ratio[y][x],v=result.fields.v_ratio[y][x],speed=Math.hypot(u,v);if(!Number.isFinite(speed)||speed<.02)continue;const px=(x+.5)/nx*width,py=(ny-y-.5)/ny*height,dx=u/speed*9,dy=-v/speed*9;ctx.beginPath();ctx.moveTo(px-dx/2,py-dy/2);ctx.lineTo(px+dx/2,py+dy/2);ctx.lineTo(px+dx/2-dx*.35+dy*.3,py+dy/2-dy*.35-dx*.3);ctx.moveTo(px+dx/2,py+dy/2);ctx.lineTo(px+dx/2-dx*.35-dy*.3,py+dy/2-dy*.35+dx*.3);ctx.stroke();}}
 ctx.fillStyle='#f5f7fa';ctx.fillRect(0,height,width,66);ctx.font='18px Pretendard, sans-serif';ctx.fillStyle='#546172';ctx.fillText('유입 → 하류   ·   '+(variable==='cp'?'압력계수 Cp':'유속비 U/U₀'),22,height+39);
 const offset=width-296;for(let i=0;i<128;i++){ctx.fillStyle=`rgb(${fieldColor(min+(max-min)*i/127,min,max).join(',')})`;ctx.fillRect(offset+i*1.5,height+22,2,12);}ctx.font='15px Pretendard, sans-serif';ctx.fillStyle='#546172';ctx.fillText(min.toFixed(2),offset-49,height+35);ctx.fillText(max.toFixed(2),offset+204,height+35);
 return{min,max};
}
