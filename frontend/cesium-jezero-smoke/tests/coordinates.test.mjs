import assert from 'node:assert/strict';
import { circularMidpoint } from '../js/coordinates.js';
assert.equal(circularMidpoint(175, -175), 180);
assert.equal(circularMidpoint(-175, 175), -180);
assert.equal(circularMidpoint(10, 30), 20);
assert.equal(circularMidpoint(350, 10), 0);
console.log('coordinates: 4 cases passed');
