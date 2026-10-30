import { test } from 'node:test';
import assert from 'node:assert/strict';
import { widgetOrder } from '../src/dashboard-layout.js';

test('saved widget layouts preserve order while removing unknown and duplicate widgets', () => {
  assert.deepEqual(widgetOrder(['expenses', 'reviews', 'trends'], ['trends', 'obsolete', 'trends', 'expenses']),
    ['trends', 'expenses', 'reviews']);
  assert.deepEqual(widgetOrder(['expenses', 'reviews'], null), ['expenses', 'reviews']);
});
