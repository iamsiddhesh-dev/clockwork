/** Paints the ground: five colours from top to foot, one light, a slow drift
 *  and a little grain. One webgl canvas does it for all of them, because a
 *  browser allows only a few, and each takes a copy. */

const COLOURS = ["#ffd9b8", "#ffe7d2", "#ffd0a6", "#ffa768", "#f47a2c"];
const LIGHT = "#fffaf3";
/** Where the light is, across and up, and how wide. */
const LIGHT_AT = [0.25, 0.75, 0.4];
/** Never drawn wider than this: it is soft, nobody can tell. */
const WIDEST = 1500;

const VERTEX = "attribute vec2 a;void main(){gl_Position=vec4(a,0.,1.);}";
const FRAGMENT = `precision highp float;
uniform vec2 size;uniform float t;uniform vec3 c0,c1,c2,c3,c4,light,at;
float hash(vec2 p){p=fract(p*vec2(123.34,456.21));p+=dot(p,p+45.32);return fract(p.x*p.y);}
float noise(vec2 p){vec2 i=floor(p),f=fract(p);f=f*f*(3.-2.*f);
  return mix(mix(hash(i),hash(i+vec2(1,0)),f.x),mix(hash(i+vec2(0,1)),hash(i+vec2(1,1)),f.x),f.y);}
float cloud(vec2 p){return noise(p)*.6+noise(p*2.1+7.)*.28+noise(p*4.3+3.)*.12;}
void main(){
  vec2 u=gl_FragCoord.xy/size;float wide=size.x/size.y;vec2 q=vec2(u.x*wide,u.y);
  float w=cloud(vec2(q.x*.8+t*.035,q.y*2.4-t*.02))-.5;
  float v=cloud(vec2(q.x*.5-t*.02+4.,q.y*5.+w*2.))-.5;
  float k=clamp(1.-u.y+w*.34+v*.1,0.,1.)*4.;
  vec3 o=mix(c0,c1,smoothstep(0.,1.1,k));o=mix(o,c2,smoothstep(.9,2.1,k));
  o=mix(o,c3,smoothstep(1.9,3.1,k));o=mix(o,c4,smoothstep(2.9,4.,k));
  float d=length(q-vec2(at.x*wide,at.y))/at.z;o=mix(o,light,exp(-d*d*1.6)*.85);
  o+=(hash(gl_FragCoord.xy*.7)-.5)*.062;
  gl_FragColor=vec4(o,1.);}`;

type Brush = (canvas: HTMLCanvasElement, time: number) => void;
let brush: Brush | null | undefined;

const rgb = (hex: string) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255);

function makeBrush(): Brush | null {
  const source = document.createElement("canvas");
  const gl = source.getContext("webgl", { antialias: false });
  if (!gl) return null;
  const program = gl.createProgram();
  for (const [type, code] of [
    [gl.VERTEX_SHADER, VERTEX],
    [gl.FRAGMENT_SHADER, FRAGMENT],
  ] as const) {
    const shader = gl.createShader(type)!;
    gl.shaderSource(shader, code);
    gl.compileShader(shader);
    gl.attachShader(program, shader);
  }
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) return null;
  gl.useProgram(program);

  // One triangle that covers everything.
  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
  const corner = gl.getAttribLocation(program, "a");
  gl.enableVertexAttribArray(corner);
  gl.vertexAttribPointer(corner, 2, gl.FLOAT, false, 0, 0);

  const of = (name: string) => gl.getUniformLocation(program, name);
  COLOURS.forEach((colour, i) => gl.uniform3fv(of(`c${i}`), rgb(colour)));
  gl.uniform3fv(of("light"), rgb(LIGHT));
  gl.uniform3fv(of("at"), LIGHT_AT);
  const size = of("size");
  const time = of("t");

  return (canvas, seconds) => {
    const scale = Math.min(1, WIDEST / canvas.clientWidth);
    const width = Math.round(canvas.clientWidth * scale);
    const height = Math.round(canvas.clientHeight * scale);
    if (!width || !height) return;
    for (const each of [source, canvas]) {
      if (each.width !== width) each.width = width;
      if (each.height !== height) each.height = height;
    }
    gl.viewport(0, 0, width, height);
    gl.uniform2f(size, width, height);
    gl.uniform1f(time, seconds);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
    canvas.getContext("2d")?.drawImage(source, 0, 0);
  };
}

export function paint(canvas: HTMLCanvasElement, time: number) {
  if (brush === undefined) brush = makeBrush();
  brush?.(canvas, time);
}
