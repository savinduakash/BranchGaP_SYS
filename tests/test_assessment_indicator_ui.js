const {readFileSync} = require('node:fs');
const {resolve} = require('node:path');
const {runInNewContext} = require('node:vm');
const assert = require('node:assert/strict');
const {test} = require('node:test');

const source = readFileSync(resolve(__dirname, '../app/assessment.js'), 'utf8');
const criteria = [
  {id:'institutions_logistics', label:'Institutions logistics', scope:'zone and property'},
  {id:'property_fit', label:'Property fit', scope:'property'},
  {id:'financial_fit', label:'Financial fit', scope:'property'},
];
const metrics = Object.fromEntries(criteria.map(criterion => [criterion.id, {verification:'missing'}]));

test('candidate indicator status follows the same scope as the evidence dropdown', () => {
  let evidenceFields;
  const controls = Object.fromEntries(
    ['value', 'source', 'score', 'rule', 'reviewer', 'observed_at', 'reviewed'].map(name => [name, {}])
  );
  const selector = {value:'institutions_logistics'};
  const documentFields = {
    '#dialog-form [name=indicator_id]': selector,
    '#indicator-guidance': {},
    '#dialog-form': {elements:controls},
  };
  const context = {
    $: key => documentFields[key],
    esc: String,
    input: () => '',
    modal: (title, description, fields) => { evidenceFields = fields; },
  };
  runInNewContext(source, context);
  const profile = {criteria, categories:{}, industry:'pharmacy'};
  const study = {assessment_profile:profile, areas:[{id:'zone', geometry:{}}], sites:[{id:'shop'}]};
  for (const [id, kind, expectProperty] of [['zone','area',false], ['shop','property',true]]) {
    context.recordAssessmentEvidence(study, id);
    assert.match(evidenceFields, /institutions_logistics/);
    const summary = context.assessmentResult(profile, {kind, metrics, categories:{}, constraints:{}});
    assert.match(summary, /institutions logistics/);
    for (const indicator of ['property_fit', 'financial_fit']) {
      assert.equal(evidenceFields.includes(indicator), expectProperty);
      assert.equal(summary.includes(indicator.replace('_',' ')), expectProperty);
    }
  }
  assert.equal(context.assessmentMetricEntries(null, {kind:'area', metrics}).length, 3);
});
