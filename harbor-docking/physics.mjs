/** Planar harbour manoeuvring model. SI units, water-fixed coordinates. */
export const BOAT = Object.freeze({
  mass: 18_000, length: 9, beam: 2.4,
  forwardThrust: 15_000, reverseThrust: 9_000,
  longitudinalDrag: 6_500, lateralDrag: 15_000,
  yawInertia: 240_000, rudderTorque: 22_000, yawDamping: 70_000,
  fuelCapacity: 80, fuelRate: .025,
});
export const BERTH = Object.freeze({x:0,y:-6,heading:Math.PI/2});
export const LIMITS = Object.freeze({position:1.25,speed:.25,heading:8*Math.PI/180,turnRate:1.5*Math.PI/180});
export const DT=.02;
export const SCENARIOS=Object.freeze({
  practice:Object.freeze({name:'Calm water',current:{x:0,y:0},start:{x:1.1,y:-43},heading:Math.PI/2,fuel:80,brief:'Learn to approach and stop gently in calm water.'}),
  crosswind:Object.freeze({name:'Cross-current',current:{x:.22,y:0},start:{x:-3,y:-43},heading:Math.PI/2,fuel:80,brief:'A current pushes the boat sideways. Counter-steer and plan ahead.'}),
  narrow:Object.freeze({name:'Narrow berth',current:{x:-.12,y:.05},start:{x:1.35,y:-43},heading:Math.PI/2,fuel:46,brief:'Less fuel and tighter approach: keep inside the marked pier walls.'}),
});
const clamp=(x,a,b)=>Math.max(a,Math.min(b,x));
export const vec=(x=0,y=0)=>({x,y});
export const add=(a,b)=>vec(a.x+b.x,a.y+b.y);
export const sub=(a,b)=>vec(a.x-b.x,a.y-b.y);
export const mul=(a,s)=>vec(a.x*s,a.y*s);
export const dot=(a,b)=>a.x*b.x+a.y*b.y;
export const mag=a=>Math.hypot(a.x,a.y);
export const wrapAngle=a=>{while(a>Math.PI)a-=2*Math.PI;while(a< -Math.PI)a+=2*Math.PI;return a;};
export function createSimulation(which='practice'){
 const c=typeof which==='string'?SCENARIOS[which]:which;if(!c)throw new Error(`Unknown scenario: ${which}`);
 return {time:0,dt:DT,accumulator:0,position:{...c.start},velocity:vec(),heading:c.heading,turnRate:0,fuel:c.fuel,current:{...c.current},controls:{throttle:0,steer:0},scenario:c.name,brief:c.brief,status:'active',collisions:0,history:[]};
}
export function setControls(s,{throttle=0,steer=0}={}){
 if(!Number.isFinite(throttle)||!Number.isFinite(steer))throw new TypeError('Controls must be finite numbers.');
 s.controls={throttle:clamp(throttle,-1,1),steer:clamp(steer,-1,1)};
}
export function relativeVelocity(s){return sub(s.velocity,s.current)};
export function metrics(s){
 const delta=sub(BERTH,s.position),range=mag(delta),speed=mag(s.velocity),headingError=Math.abs(wrapAngle(s.heading-BERTH.heading));
 return {range,speed,headingError,headingDegrees:headingError*180/Math.PI,turnRate:Math.abs(s.turnRate),turnRateDegrees:Math.abs(s.turnRate)*180/Math.PI,canDock:range<=LIMITS.position&&speed<=LIMITS.speed&&headingError<=LIMITS.heading&&Math.abs(s.turnRate)<=LIMITS.turnRate};
}
function acceleration(s,theta,vx,vy,throttle,steer,omega){
 const forward=vec(Math.cos(theta),Math.sin(theta)),side=vec(-forward.y,forward.x),relative=vec(vx-s.current.x,vy-s.current.y);
 const along=dot(relative,forward),across=dot(relative,side);
 const thrust=throttle>=0?BOAT.forwardThrust*throttle:BOAT.reverseThrust*throttle;
 const drag=add(mul(forward,-BOAT.longitudinalDrag*along),mul(side,-BOAT.lateralDrag*across));
 const rudderEffect=clamp(Math.abs(along)/1.2,0,1)*Math.sign(along);
 const signedRudder=(along<-.05?-1:1)*(.25+.75*rudderEffect);
 const torque=steer*BOAT.rudderTorque*signedRudder-BOAT.yawDamping*omega;
 return {ax:(drag.x+thrust*forward.x)/BOAT.mass,ay:(drag.y+thrust*forward.y)/BOAT.mass,alpha:torque/BOAT.yawInertia};
}
function derivative(y,s,throttle,steer){const [x,Y,vx,vy,h,w,fuel]=y,a=acceleration(s,h,vx,vy,throttle,steer,w);return [vx,vy,a.ax,a.ay,w,a.alpha,-(Math.abs(throttle)>1e-8?BOAT.fuelRate:0)];}
function rk4(y,dt,f){const k1=f(y),stage=(k,c)=>y.map((z,i)=>z+c*k[i]),k2=f(stage(k1,dt/2)),k3=f(stage(k2,dt/2)),k4=f(stage(k3,dt));return y.map((z,i)=>z+dt*(k1[i]+2*k2[i]+2*k3[i]+k4[i])/6);}
function pointInRect(p,r){return p.x>=r.x&&p.x<=r.x+r.w&&p.y>=r.y&&p.y<=r.y+r.h;}
function polygonIntersectsRect(poly,r){
 const rect=[vec(r.x,r.y),vec(r.x+r.w,r.y),vec(r.x+r.w,r.y+r.h),vec(r.x,r.y+r.h)];
 const axes=[vec(1,0),vec(0,1)];for(let i=0;i<poly.length;i++){const e=sub(poly[(i+1)%poly.length],poly[i]);axes.push(vec(-e.y,e.x));}
 for(const axis of axes){let pmin=Infinity,pmax=-Infinity,rmin=Infinity,rmax=-Infinity;for(const p of poly){const d=dot(p,axis);pmin=Math.min(pmin,d);pmax=Math.max(pmax,d);}for(const p of rect){const d=dot(p,axis);rmin=Math.min(rmin,d);rmax=Math.max(rmax,d);}if(pmax<=rmin||rmax<=pmin)return false;}
 return true;
}
export const OBSTACLES=Object.freeze([
 Object.freeze({x:-3.8,y:-15,w:1.5,h:17,name:'west pier'}),
 Object.freeze({x:2.3,y:-15,w:1.5,h:17,name:'east pier'}),
 Object.freeze({x:-3.8,y:2,w:7.6,h:1.5,name:'end of pier'}),
]);
export function hullCorners(s){const f=vec(Math.cos(s.heading),Math.sin(s.heading)),side=vec(-f.y,f.x),a=BOAT.length/2,b=BOAT.beam/2;return [[a,b],[a,-b],[-a,-b],[-a,b]].map(([u,v])=>add(s.position,add(mul(f,u),mul(side,v))));}
export function collidingObstacle(s){const hull=hullCorners(s);return OBSTACLES.find(o=>polygonIntersectsRect(hull,o))?.name??null;}
function dockArea(s){return Math.abs(s.position.x-BERTH.x)<=2.0&&s.position.y>=-12&&s.position.y<=1;}
function step(s,dt){if(s.status!=='active')return;
 const old={...s.position},c=s.controls,throttle=s.fuel>0?c.throttle:0;
 const y=[s.position.x,s.position.y,s.velocity.x,s.velocity.y,s.heading,s.turnRate,s.fuel];
 const out=rk4(y,dt,a=>derivative(a,s,throttle,c.steer));
 s.position=vec(out[0],out[1]);s.velocity=vec(out[2],out[3]);s.heading=wrapAngle(out[4]);s.turnRate=out[5];s.fuel=Math.max(0,Math.min(s.fuel,out[6]));s.time+=dt;
 const hit=collidingObstacle(s);if(hit){s.status='collision';s.collision=hit;s.collisions++;return;}
 const m=metrics(s);if(dockArea(s)&&m.canDock){s.status='docked';s.velocity=vec();s.turnRate=0;return;}
 if(s.position.y>8||Math.abs(s.position.x)>35||s.position.y< -58){s.status='out-of-bounds';return;}
 if(Math.hypot(s.position.x-old.x,s.position.y-old.y)>0&&Math.floor(s.time/.1)>s.history.length)s.history.push({...s.position});
}
export function advance(s,elapsed,{maxFrame=.5,maxSteps=100}={}){
 if(!Number.isFinite(elapsed)||elapsed<0)throw new RangeError('Elapsed time must be finite and non-negative.');
 s.accumulator+=Math.min(elapsed,maxFrame);let n=0;while(s.accumulator+Number.EPSILON>=s.dt&&n<maxSteps&&s.status==='active'){step(s,s.dt);s.accumulator-=s.dt;n++;}
 if(n===maxSteps&&s.accumulator>=s.dt)s.accumulator%=s.dt;return n;
}
export function simulate(s,seconds){if(!Number.isFinite(seconds)||seconds<0)throw new RangeError('Duration must be finite and non-negative.');const n=Math.floor((seconds+1e-12)/s.dt);for(let i=0;i<n&&s.status==='active';i++)step(s,s.dt);return s;}
