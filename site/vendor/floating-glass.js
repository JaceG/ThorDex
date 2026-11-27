// HorizonX "Floating Glass" shader, exported 2026-11-27 (HTML export, made a module). Original HorizonX code.
const defaults = {
  colorA: '#9d9d9d', colorB: '#f3f3f3', colorC: '#171717',
  speed: 0.649999, scale: 1, refraction: 1, contrast: 1, intensity: 1,
  grain: 0.799999, phase: 0, animate: true
};
const controls = [
  { key: 'speed', min: 0, max: 2 },
  { key: 'scale', min: 0.6, max: 1.6 },
  { key: 'refraction', min: 0, max: 2 },
  { key: 'contrast', min: 0.500001, max: 1.79999 },
  { key: 'intensity', min: 0.299999, max: 1.79999 },
  { key: 'grain', min: 0, max: 1 },
  { key: 'phase', min: 0, max: 30 }
];
const colourControls = [{ key: 'colorA' }, { key: 'colorB' }, { key: 'colorC' }];
function resolveState(input = {}) {
  const state = { ...defaults };
  for (const control of controls) {
    const value = Number(input[control.key] ?? defaults[control.key]);
    state[control.key] = Number.isFinite(value)
      ? Math.min(control.max, Math.max(control.min, value)) : defaults[control.key];
  }
  for (const { key } of colourControls) {
    state[key] = /^#[0-9a-f]{6}$/i.test(input[key] ?? '') ? input[key] : defaults[key];
  }
  state.animate = typeof input.animate === 'boolean' ? input.animate : defaults.animate;
  return state;
}
const rgb = (hex) => [1, 3, 5].map((offset) => parseInt(hex.slice(offset, offset + 2), 16) / 255);
const vertexSource = `
attribute vec2 position;
void main() { gl_Position = vec4(position, 0.0, 1.00001); }
`;
const fragmentSource = `
precision highp float;
uniform vec2 resolution;
uniform float time, scale, refraction, contrast, intensity, grain;
uniform vec3 colorA, colorB, colorC;
float hash(vec2 p) { return fract(sin(dot(p,vec2(127.1,311.7)))*43758.5453); }
float bell(vec2 p, vec2 c, vec2 r) { vec2 q=(p-c)/r; return exp(-dot(q,q)); }
vec2 cubic(float t, vec2 a, vec2 b, vec2 c, vec2 d) {
  float u=1.0-t; return u*u*u*a+3.0*u*u*t*b+3.0*u*t*t*c+t*t*t*d;
}
float profile(float x, vec2 a, vec2 b, vec2 c, vec2 d) {
  float lo=0.0, hi=1.0;
  for(int i=0;i<12;i++) {
    float mid=(lo+hi)*.5;
    if(cubic(mid,a,b,c,d).x<x) lo=mid; else hi=mid;
  }
  return cubic((lo+hi)*.5,a,b,c,d).y;
}
void main() {
  float fieldHeight=min(resolution.y,resolution.x/1.7804154);
  vec2 p=(gl_FragCoord.xy-resolution*.5)/fieldHeight/scale;
  p=vec2(p.x/1.7804154+.5,.5-p.y);
  p.x+=(refraction-1.0)*.025*sin(p.y*4.0);
  float t=time*.22;
  float opening=min((.5-.5*cos(t+.72))*refraction,1.0);
  p.x+=.009*sin(t*.67)+.009*(sin(p.y*4.0+t*.83)-sin(p.y*4.0))*refraction;
  p.y+=.012*(sin(t*.53+p.x*2.0)-sin(p.x*2.0))*refraction;
  vec3 col=colorC;
  float left=bell(p,vec2(.155+.18*max(p.y,0.0)-.09*opening,.30),vec2(.205,.49));
  left=pow(left,1.25);
  left*=1.0-.65*opening;
  float hot=bell(p,vec2(.212,.055),vec2(.145,.335))*(1.0-.82*opening);
  col=mix(col,colorA*.88,clamp(left*1.14*intensity,0.0,1.0));
  col=mix(col,colorB,clamp(hot*1.04*intensity,0.0,1.0));
  float right=bell(p,vec2(.698+.055*opening,.225+.38*opening),vec2(.17,.27));
  col=mix(col,colorA*.69,right*.91);
  float rightHot=bell(p,vec2(.705+.06*opening,.25+.30*opening),vec2(.145,.20));
  col=mix(col,colorB,rightHot*(.82-.55*opening)*intensity);
  float glint=bell(p,vec2(.858,.32+.28*opening),vec2(.107,.079));
  col=mix(col,colorA*.85,glint*.68*intensity);
  float upperLight=bell(p,vec2(.88,.05+.21*opening),vec2(.15,.105));
  col=mix(col,colorA,upperLight*.7*intensity);
  float boundary;
  if(p.y<.17) boundary=.357-.018*pow((p.y-.17)/.17,2.0);
  else boundary=profile(p.y,vec2(.17,.357),vec2(.61,.229),vec2(.86,.326),vec2(1.08,.573));
  float blur=.002+.018*smoothstep(.27,.83,p.y);
  float cavity=smoothstep(boundary-blur,boundary+blur,p.x);
  cavity*=1.0-smoothstep(.575,.653,p.x);
  col=mix(col,colorC,cavity*.985);
  float pocket=bell(p,vec2(.892,.215+.18*opening),vec2(.148,.12));
  col=mix(col,colorC,clamp(pocket*1.6,0.0,1.0));
  col+=colorA*.45*bell(p,vec2(.355,.855),vec2(.125,.19))*intensity;
  float lowerLift=.09*sin(t*1.23+.3)*refraction;
  float outer=profile(p.x,vec2(.303,.52),vec2(.308,1.035),vec2(.637,1.206),vec2(.85,.908));
  float inner=profile(p.x,vec2(.525,.65+lowerLift),vec2(.545,.94),vec2(.715,.995),vec2(.85,.908));
  if(p.x<.525) inner=profile(p.x,vec2(.303,.52),vec2(.314,.76),vec2(.505,.96),vec2(.525,.65+lowerLift));
  float lowerSpan=step(.303,p.x)*step(p.x,.85);
  float under=(1.0-smoothstep(outer-.003,outer+.003,p.y))*lowerSpan;
  float edgeBlur=mix(.04,.0015,smoothstep(.44,.485,p.x));
  float innerMask=smoothstep(inner-edgeBlur,inner+edgeBlur,p.y);
  float sheet=under*innerMask;
  float width=max(outer-inner,.004);
  float v=clamp((p.y-inner)/width,0.0,1.0);
  float rim=exp(-v*4.0);
  float outerRim=exp(-(1.0-v)*25.0);
  vec3 lower=colorC+colorA*(.13+.72*rim+.40*outerRim)*intensity;
  lower+=colorB*.045*exp(-v*50.0)*intensity;
  lower=mix(col,lower,smoothstep(.31,.54,p.x));
  lower=mix(lower,col,(1.0-smoothstep(.47,.495,p.x))*exp(-v*4.0));
  col=mix(col,lower,sheet);
  vec2 start=mix(vec2(.421,.10),vec2(.345,.54),opening);
  vec2 tip=vec2(.85,.088);
  float top=profile(p.x,start,mix(vec2(.530,-.120),vec2(.365,.08),opening),mix(vec2(.706,-.058),vec2(.640,-.14),opening),tip);
  vec2 fold=vec2(.535-.02*opening,.26+.30*opening);
  float bottom=profile(p.x,fold,vec2(fold.x+.014,.09),vec2(.70,-.07),tip);
  if(p.x<fold.x) bottom=profile(p.x,start,vec2(.45,start.y+.06),vec2(.50,fold.y),fold);
  float lip=step(start.x,p.x)*step(p.x,tip.x)*smoothstep(top-.001,top+.001,p.y)*(1.0-smoothstep(bottom-.001,bottom+.001,p.y));
  float w=clamp((p.y-top)/max(bottom-top,.001),0.0,1.0);
  vec3 upper=mix(colorA*.75,colorA*.43,smoothstep(.18,1.0,w));
  float broadHighlight=bell(p,vec2(.59+.035*sin(t),.08+.08*opening),vec2(.19,.21));
  upper*=1.0-.48*opening;
  upper=mix(upper,colorB,clamp(exp(-w*32.0)*.75+exp(-(1.0-w)*30.0)*.22+broadHighlight*(.95-.80*opening),0.0,1.0));
  float upperPocket=bell(p,vec2(.625-.055*opening,.09+.03*opening),vec2(.045+.025*opening,.087));
  upper=mix(upper,colorC,upperPocket*.9);
  col=mix(col,upper*intensity,lip);
  vec2 tex=vec2(p.x*1200.0,p.y*674.0);
  float woven=sin((tex.x+tex.y*.30)*2.48)*sin((tex.y-tex.x*.32)*2.55);
  float texture=(hash(floor(tex))-.5)*.065+woven*.070;
  col=pow(max(col,vec3(0.0)),vec3(contrast));
  col+=texture*grain*(.22+sqrt(max(dot(col,vec3(.2126,.7152,.0722)),0.0)));
  gl_FragColor=vec4(clamp(col,0.0,1.0),1.0);
}
`;

export function mountFloatingGlass(canvas, initial = {}, onError = () => {}) {
  let state = resolveState(initial);
  let gl, program, buffer, shaders = [], uniforms = {};
  let frame = 0, last = 0, time = 0, visible = true, destroyed = false, lost = false;
  const motion = window.matchMedia('(prefers-reduced-motion: reduce)');

  function release() {
    if (gl) {
      shaders.forEach((shader) => gl.deleteShader(shader));
      if (buffer) gl.deleteBuffer(buffer);
      if (program) gl.deleteProgram(program);
    }
    shaders = []; program = null; buffer = null;
  }
  function initialize() {
    gl = canvas.getContext('webgl', { alpha: true, premultipliedAlpha: true, antialias: false, powerPreference: 'low-power' });
    if (!gl) throw new Error('WebGL is unavailable in this browser.');
    const compile = (type, source) => {
      const shader = gl.createShader(type);
      shaders.push(shader);
      gl.shaderSource(shader, source); gl.compileShader(shader);
      if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) throw new Error('The shader could not be compiled.');
      return shader;
    };
    program = gl.createProgram();
    gl.attachShader(program, compile(gl.VERTEX_SHADER, vertexSource));
    gl.attachShader(program, compile(gl.FRAGMENT_SHADER, fragmentSource));
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error('The shader could not be initialized.');
    gl.useProgram(program);
    buffer = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1,-1, 1,-1, -1,1, -1,1, 1,-1, 1,1]), gl.STATIC_DRAW);
    const position = gl.getAttribLocation(program, 'position');
    gl.enableVertexAttribArray(position); gl.vertexAttribPointer(position, 2, gl.FLOAT, false, 0, 0);
    for (const key of ['resolution', 'time', ...controls.map(({ key }) => key), ...colourControls.map(({ key }) => key)]) {
      uniforms[key] = gl.getUniformLocation(program, key);
    }
    onError('');
  }
  function draw() {
    if (destroyed || lost || !program) return;
    const box = canvas.getBoundingClientRect();
    const dpr = Math.min(window.devicePixelRatio || 1, 2, 1600 / Math.max(1, box.width, box.height));
    const width = Math.max(1, Math.round(box.width * dpr));
    const height = Math.max(1, Math.round(box.height * dpr));
    if (canvas.width !== width || canvas.height !== height) { canvas.width = width; canvas.height = height; }
    gl.viewport(0, 0, width, height); gl.useProgram(program);
    gl.uniform2f(uniforms.resolution, width, height);
    gl.uniform1f(uniforms.time, time + state.phase);
    for (const { key } of controls) gl.uniform1f(uniforms[key], state[key]);
    for (const { key } of colourControls) gl.uniform3fv(uniforms[key], rgb(state[key]));
    gl.drawArrays(gl.TRIANGLES, 0, 6);
  }
  function tick(now) {
    frame = 0;
    const delta = last ? Math.min((now - last) / 1000, 0.05) : 1 / 60;
    time += delta * state.speed;
    last = now; draw(); schedule();
  }
  function schedule() {
    if (!frame && !destroyed && !lost && program && visible && !document.hidden && state.animate && state.speed > 0 && !motion.matches) {
      frame = requestAnimationFrame(tick);
    }
  }
  function refresh() {
    cancelAnimationFrame(frame); frame = 0; last = 0; draw(); schedule();
  }
  function contextLost(event) {
    event.preventDefault(); lost = true; cancelAnimationFrame(frame); frame = 0;
    onError('The graphics context was interrupted. Waiting to reconnect…');
  }
  function contextRestored() {
    lost = false; shaders = []; program = null; buffer = null;
    try { initialize(); refresh(); } catch (error) { release(); onError(error.message); }
  }
  try { initialize(); } catch (error) { release(); onError(error.message); }
  const resize = new ResizeObserver(refresh); resize.observe(canvas);
  const intersection = new IntersectionObserver(([entry]) => { visible = entry.isIntersecting; refresh(); });
  intersection.observe(canvas);
  motion.addEventListener('change', refresh);
  document.addEventListener('visibilitychange', refresh);
  canvas.addEventListener('webglcontextlost', contextLost);
  canvas.addEventListener('webglcontextrestored', contextRestored);
  refresh();
  return {
    update(next) { state = resolveState(next); refresh(); },
    destroy() {
      destroyed = true; cancelAnimationFrame(frame); resize.disconnect(); intersection.disconnect();
      motion.removeEventListener('change', refresh); document.removeEventListener('visibilitychange', refresh);
      canvas.removeEventListener('webglcontextlost', contextLost); canvas.removeEventListener('webglcontextrestored', contextRestored);
      release();
    }
  };
}
