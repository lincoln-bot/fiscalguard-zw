import test from 'node:test';
import assert from 'node:assert/strict';
import {exposure,trace} from '../frontend/src/workflow.ts';
test('exposure separates currencies and missing values',()=>{
 const base={supplier_name:'Test',invoice_id:1,category:'At risk',currency:'USD',vat_amount:1.15};
 const groups=exposure([base,base,{...base,vat_amount:null},{...base,currency:'ZiG'},{...base,category:'Ready to claim'}]);
 assert.equal(groups.length,2);assert.deepEqual(groups[0][1],{amount:230,unknown:1});
 assert.match(trace("Shop\nDate: 01/02/2026","invoice_date","2026-02-01"),/Line 2/);
});
