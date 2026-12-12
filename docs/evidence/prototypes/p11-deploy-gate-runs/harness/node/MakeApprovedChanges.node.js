"use strict";
// Spike DG-S2: the built n8n-node-pack/src/nodes/MakeApprovedChanges.node.ts with one change, the
// design DG7 builds. When our API answers a test run's write with "test": true, the block ends the
// test there as passed: it makes nothing, notes what it would make, and passes no item on, so n8n
// runs no block after it and the execution ends as a success. Every other answer is handled as the
// built block handles it.
Object.defineProperty(exports, "__esModule", { value: true });
exports.MakeApprovedChanges = void 0;
const n8n_workflow_1 = require("n8n-workflow");
const api_1 = require("../api");
class MakeApprovedChanges {
    description = {
        displayName: 'Make the approved changes',
        name: 'wabMakeApprovedChanges',
        icon: 'file:write.svg',
        group: ['output'],
        version: 1,
        subtitle: 'Jira',
        description: 'Our block. Makes the changes an Approver approved. Our platform holds the keys and checks for approval as it writes.',
        defaults: { name: 'Make the approved changes' },
        inputs: ['main'],
        outputs: ['main'],
        properties: [],
    };
    async execute() {
        const answer = await (0, api_1.callApi)(this, 'calls/write', {});
        const { made, of, results } = answer;
        if (typeof made !== 'number' || typeof of !== 'number') {
            throw new n8n_workflow_1.NodeOperationError(this.getNode(), 'Our platform sent an answer this block cannot read.');
        }
        if (answer.test === true) {
            this.customData.set('wab_test', `Test run passed. It would make ${of}. Nothing was written.`);
            return [[]];
        }
        if (made < of)
            throw new n8n_workflow_1.NodeOperationError(this.getNode(), `${made} of ${of} made`);
        return [[{ json: { made, of, results: results ?? [] } }]];
    }
}
exports.MakeApprovedChanges = MakeApprovedChanges;
