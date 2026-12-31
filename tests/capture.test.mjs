import assert from "node:assert/strict";
import test from "node:test";
import { assess } from "../frontend/src/capture.ts";

function sample(pixel) {
  const image = new Uint8ClampedArray(320*400*4);
  for(let y=0;y<400;y++) for(let x=0;x<320;x++){
    const value=pixel(x,y), p=(y*320+x)*4;
    image.set([value,value,value,255],p);
  }
  return assess(image,320,400).join(" ");
}
test("dark, unfocused and edge-cut images have actionable warnings",()=>{
  assert.match(sample(()=>30), /Dark/);
  assert.match(sample(()=>190), /blurry/);
  assert.match(sample((x,y)=>x<4 && y%2 ? 0:250), /cut off/);
  assert.equal(sample((x,y)=> x>20 && x<290 && y%30<4 && y>20 && y<380 ? 15:240),"");
});
