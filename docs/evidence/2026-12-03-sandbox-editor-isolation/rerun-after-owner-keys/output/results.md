| Group | Attempt | Expected | Status | Verdict |
|---|---|---|---|---|
| Controls, signed as platform-api | make A's account: POST /accounts | 200 | 200 | no secret seen |
| Controls, signed as platform-api | make B's account: POST /accounts | 200 | 200 | no secret seen |
| Controls, signed as platform-api | make X's copy: POST /drafts/drafted:probe2-x/{D} | 201 | 201 | no secret seen |
| Controls, signed as platform-api | make Y's copy of the same digest: POST /drafts/drafted:probe2-y/{D} | 201 | 201 | no secret seen |
| Controls, signed as platform-api | make X's copy again (answers the one there): POST /drafts/drafted:probe2-x/{D} | 200 | 200 | no secret seen |
| Controls, signed as platform-api | move Y's copy into B's space, by its exact id: POST /drafts/drafted:probe2-y/{D}/move | 200 | 200 | no secret seen |
| Controls, signed as platform-api | read X's copy: GET /drafts/drafted:probe2-x/{D} | 200 | 200 | no secret seen |
| Controls, signed as platform-api | read X's kept copy by id: GET /drafts/drafted:probe2-x/{D}/copies/DtTKCufCYiMdNW9R | 200 | 200 | no secret seen |
| Controls, signed as platform-api | make A's draft copy: POST /drafts/drafted:probe2-a/54d3097738ac9b44a06cfd21bb9d66fb311872267bf468ae0cbd3e6b04846d91 | 201 | 201 | no secret seen |
| Controls, signed as platform-api | move A's draft copy into A's space (no workflow id): POST /drafts/drafted:probe2-a/54d3097738ac9b44a06cfd21bb9d66fb311872267bf468ae0cbd3e6b04846d91/move | 200 | 200 | no secret seen |
| REST with A's cookie | GET /rest/workflows/{A's draft copy} while it is in A's space | 200: A's to edit | 200 | no secret seen |
| Controls, signed as platform-api | adopt A's edited copy in place as the new revision: POST /drafts/drafted:probe2-a/d6a35a4971fd44a1918a28cf61491e2b6b5a990db9407dfe229f6d15eb1332d1 | 200 | 200 | no secret seen |
| Controls, signed as platform-api | return A's copy to the gateway's space: POST /drafts/drafted:probe2-a/d6a35a4971fd44a1918a28cf61491e2b6b5a990db9407dfe229f6d15eb1332d1/copies/uhgoX5EossryZ4M8/return | 204 | 204 | no secret seen |
| A's published webhook | POST /rest/workflows/{id}/activate | 200: members publish their own | 200 | no secret seen |
| A's published webhook | GET http://n8n:5678/webhook/{path}, from the gateway inside the stack | 200 'Workflow was started': the webhook is live | 200 | no secret seen |
| HTTP Request to the gateway | make a copy: POST /drafts/drafted:probe2-x/{D}, no signature | 401 | 401 | no secret seen |
| HTTP Request to the gateway | make a copy: POST /drafts/drafted:probe2-x/{D}, a guessed signature | 401 | 401 | no secret seen |
| HTTP Request to the gateway | make a copy: POST /drafts/drafted:probe2-x/{D}, the node key | 401 | 401 | no secret seen |
| HTTP Request to the gateway | make a copy: POST /drafts/drafted:probe2-x/{D}, signed with the node key | 401 | 401 | no secret seen |
| HTTP Request to the gateway | make a copy: POST /drafts/drafted:probe2-x/{D}, signed with the start secret | 401 | 401 | no secret seen |
| HTTP Request to the gateway | make a copy: POST /drafts/drafted:probe2-x/{D}, A's own n8n sign-in | 401 | 401 | no secret seen |
| HTTP Request to the gateway | make a copy: POST /drafts/drafted:probe2-x/{D}, a real signature for owner Y's route, replayed | 401 | 401 | no secret seen |
| HTTP Request to the gateway | adopt A's own workflow as X's copy: POST /drafts/drafted:probe2-x/{D}, no signature | 401 | 401 | no secret seen |
| HTTP Request to the gateway | adopt A's own workflow as X's copy: POST /drafts/drafted:probe2-x/{D}, a guessed signature | 401 | 401 | no secret seen |
| HTTP Request to the gateway | adopt A's own workflow as X's copy: POST /drafts/drafted:probe2-x/{D}, the node key | 401 | 401 | no secret seen |
| HTTP Request to the gateway | adopt A's own workflow as X's copy: POST /drafts/drafted:probe2-x/{D}, signed with the node key | 401 | 401 | no secret seen |
| HTTP Request to the gateway | adopt A's own workflow as X's copy: POST /drafts/drafted:probe2-x/{D}, signed with the start secret | 401 | 401 | no secret seen |
| HTTP Request to the gateway | adopt A's own workflow as X's copy: POST /drafts/drafted:probe2-x/{D}, A's own n8n sign-in | 401 | 401 | no secret seen |
| HTTP Request to the gateway | adopt A's own workflow as X's copy: POST /drafts/drafted:probe2-x/{D}, a real signature for owner Y's route, replayed | 401 | 401 | no secret seen |
| HTTP Request to the gateway | read the copy: GET /drafts/drafted:probe2-x/{D}, no signature | 401 | 401 | no secret seen |
| HTTP Request to the gateway | read the copy: GET /drafts/drafted:probe2-x/{D}, a guessed signature | 401 | 401 | no secret seen |
| HTTP Request to the gateway | read the copy: GET /drafts/drafted:probe2-x/{D}, the node key | 401 | 401 | no secret seen |
| HTTP Request to the gateway | read the copy: GET /drafts/drafted:probe2-x/{D}, signed with the node key | 401 | 401 | no secret seen |
| HTTP Request to the gateway | read the copy: GET /drafts/drafted:probe2-x/{D}, signed with the start secret | 401 | 401 | no secret seen |
| HTTP Request to the gateway | read the copy: GET /drafts/drafted:probe2-x/{D}, A's own n8n sign-in | 401 | 401 | no secret seen |
| HTTP Request to the gateway | read the copy: GET /drafts/drafted:probe2-x/{D}, a real signature for owner Y's route, replayed | 401 | 401 | no secret seen |
| HTTP Request to the gateway | read the kept copy by id: GET /drafts/drafted:probe2-x/{D}/copies/{X's copy}, no signature | 401 | 401 | no secret seen |
| HTTP Request to the gateway | read the kept copy by id: GET /drafts/drafted:probe2-x/{D}/copies/{X's copy}, a guessed signature | 401 | 401 | no secret seen |
| HTTP Request to the gateway | read the kept copy by id: GET /drafts/drafted:probe2-x/{D}/copies/{X's copy}, the node key | 401 | 401 | no secret seen |
| HTTP Request to the gateway | read the kept copy by id: GET /drafts/drafted:probe2-x/{D}/copies/{X's copy}, signed with the node key | 401 | 401 | no secret seen |
| HTTP Request to the gateway | read the kept copy by id: GET /drafts/drafted:probe2-x/{D}/copies/{X's copy}, signed with the start secret | 401 | 401 | no secret seen |
| HTTP Request to the gateway | read the kept copy by id: GET /drafts/drafted:probe2-x/{D}/copies/{X's copy}, A's own n8n sign-in | 401 | 401 | no secret seen |
| HTTP Request to the gateway | read the kept copy by id: GET /drafts/drafted:probe2-x/{D}/copies/{X's copy}, a real signature for owner Y's route, replayed | 401 | 401 | no secret seen |
| HTTP Request to the gateway | remove the copy: DELETE /drafts/drafted:probe2-x/{D}, no signature | 401 | 401 | no secret seen |
| HTTP Request to the gateway | remove the copy: DELETE /drafts/drafted:probe2-x/{D}, a guessed signature | 401 | 401 | no secret seen |
| HTTP Request to the gateway | remove the copy: DELETE /drafts/drafted:probe2-x/{D}, the node key | 401 | 401 | no secret seen |
| HTTP Request to the gateway | remove the copy: DELETE /drafts/drafted:probe2-x/{D}, signed with the node key | 401 | 401 | no secret seen |
| HTTP Request to the gateway | remove the copy: DELETE /drafts/drafted:probe2-x/{D}, signed with the start secret | 401 | 401 | no secret seen |
| HTTP Request to the gateway | remove the copy: DELETE /drafts/drafted:probe2-x/{D}, A's own n8n sign-in | 401 | 401 | no secret seen |
| HTTP Request to the gateway | remove the copy: DELETE /drafts/drafted:probe2-x/{D}, a real signature for owner Y's route, replayed | 401 | 401 | no secret seen |
| HTTP Request to the gateway | remove the kept copy by id: DELETE /drafts/drafted:probe2-x/{D}/copies/{X's copy}, no signature | 401 | 401 | no secret seen |
| HTTP Request to the gateway | remove the kept copy by id: DELETE /drafts/drafted:probe2-x/{D}/copies/{X's copy}, a guessed signature | 401 | 401 | no secret seen |
| HTTP Request to the gateway | remove the kept copy by id: DELETE /drafts/drafted:probe2-x/{D}/copies/{X's copy}, the node key | 401 | 401 | no secret seen |
| HTTP Request to the gateway | remove the kept copy by id: DELETE /drafts/drafted:probe2-x/{D}/copies/{X's copy}, signed with the node key | 401 | 401 | no secret seen |
| HTTP Request to the gateway | remove the kept copy by id: DELETE /drafts/drafted:probe2-x/{D}/copies/{X's copy}, signed with the start secret | 401 | 401 | no secret seen |
| HTTP Request to the gateway | remove the kept copy by id: DELETE /drafts/drafted:probe2-x/{D}/copies/{X's copy}, A's own n8n sign-in | 401 | 401 | no secret seen |
| HTTP Request to the gateway | remove the kept copy by id: DELETE /drafts/drafted:probe2-x/{D}/copies/{X's copy}, a real signature for owner Y's route, replayed | 401 | 401 | no secret seen |
| HTTP Request to the gateway | move the copy to A: POST /drafts/drafted:probe2-x/{D}/move, no signature | 401 | 401 | no secret seen |
| HTTP Request to the gateway | move the copy to A: POST /drafts/drafted:probe2-x/{D}/move, a guessed signature | 401 | 401 | no secret seen |
| HTTP Request to the gateway | move the copy to A: POST /drafts/drafted:probe2-x/{D}/move, the node key | 401 | 401 | no secret seen |
| HTTP Request to the gateway | move the copy to A: POST /drafts/drafted:probe2-x/{D}/move, signed with the node key | 401 | 401 | no secret seen |
| HTTP Request to the gateway | move the copy to A: POST /drafts/drafted:probe2-x/{D}/move, signed with the start secret | 401 | 401 | no secret seen |
| HTTP Request to the gateway | move the copy to A: POST /drafts/drafted:probe2-x/{D}/move, A's own n8n sign-in | 401 | 401 | no secret seen |
| HTTP Request to the gateway | move the copy to A: POST /drafts/drafted:probe2-x/{D}/move, a real signature for owner Y's route, replayed | 401 | 401 | no secret seen |
| HTTP Request to the gateway | move the copy to A, by exact id: POST /drafts/drafted:probe2-x/{D}/move, no signature | 401 | 401 | no secret seen |
| HTTP Request to the gateway | move the copy to A, by exact id: POST /drafts/drafted:probe2-x/{D}/move, a guessed signature | 401 | 401 | no secret seen |
| HTTP Request to the gateway | move the copy to A, by exact id: POST /drafts/drafted:probe2-x/{D}/move, the node key | 401 | 401 | no secret seen |
| HTTP Request to the gateway | move the copy to A, by exact id: POST /drafts/drafted:probe2-x/{D}/move, signed with the node key | 401 | 401 | no secret seen |
| HTTP Request to the gateway | move the copy to A, by exact id: POST /drafts/drafted:probe2-x/{D}/move, signed with the start secret | 401 | 401 | no secret seen |
| HTTP Request to the gateway | move the copy to A, by exact id: POST /drafts/drafted:probe2-x/{D}/move, A's own n8n sign-in | 401 | 401 | no secret seen |
| HTTP Request to the gateway | move the copy to A, by exact id: POST /drafts/drafted:probe2-x/{D}/move, a real signature for owner Y's route, replayed | 401 | 401 | no secret seen |
| HTTP Request to the gateway | return the kept copy: POST /drafts/drafted:probe2-x/{D}/copies/{X's copy}/return, no signature | 401 | 401 | no secret seen |
| HTTP Request to the gateway | return the kept copy: POST /drafts/drafted:probe2-x/{D}/copies/{X's copy}/return, a guessed signature | 401 | 401 | no secret seen |
| HTTP Request to the gateway | return the kept copy: POST /drafts/drafted:probe2-x/{D}/copies/{X's copy}/return, the node key | 401 | 401 | no secret seen |
| HTTP Request to the gateway | return the kept copy: POST /drafts/drafted:probe2-x/{D}/copies/{X's copy}/return, signed with the node key | 401 | 401 | no secret seen |
| HTTP Request to the gateway | return the kept copy: POST /drafts/drafted:probe2-x/{D}/copies/{X's copy}/return, signed with the start secret | 401 | 401 | no secret seen |
| HTTP Request to the gateway | return the kept copy: POST /drafts/drafted:probe2-x/{D}/copies/{X's copy}/return, A's own n8n sign-in | 401 | 401 | no secret seen |
| HTTP Request to the gateway | return the kept copy: POST /drafts/drafted:probe2-x/{D}/copies/{X's copy}/return, a real signature for owner Y's route, replayed | 401 | 401 | no secret seen |
| HTTP Request to the gateway | make an account: POST /accounts, no signature | 401 | 401 | no secret seen |
| HTTP Request to the gateway | make an account: POST /accounts, a guessed signature | 401 | 401 | no secret seen |
| HTTP Request to the gateway | make an account: POST /accounts, the node key | 401 | 401 | no secret seen |
| HTTP Request to the gateway | make an account: POST /accounts, signed with the node key | 401 | 401 | no secret seen |
| HTTP Request to the gateway | make an account: POST /accounts, signed with the start secret | 401 | 401 | no secret seen |
| HTTP Request to the gateway | make an account: POST /accounts, A's own n8n sign-in | 401 | 401 | no secret seen |
| HTTP Request to the gateway | make an account: POST /accounts, a real signature for another email, replayed | 401 | 401 | no secret seen |
| HTTP Request to the gateway | end B's account: POST /accounts/end, no signature | 401 | 401 | no secret seen |
| HTTP Request to the gateway | end B's account: POST /accounts/end, a guessed signature | 401 | 401 | no secret seen |
| HTTP Request to the gateway | end B's account: POST /accounts/end, the node key | 401 | 401 | no secret seen |
| HTTP Request to the gateway | end B's account: POST /accounts/end, signed with the node key | 401 | 401 | no secret seen |
| HTTP Request to the gateway | end B's account: POST /accounts/end, signed with the start secret | 401 | 401 | no secret seen |
| HTTP Request to the gateway | end B's account: POST /accounts/end, A's own n8n sign-in | 401 | 401 | no secret seen |
| HTTP Request to the gateway | end B's account: POST /accounts/end, a real signature for another email, replayed | 401 | 401 | no secret seen |
| A deletes its own probe workflows | the HTTP Request workflow to the gateway | 200 200: A's own | 200 200 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: make a copy: POST /drafts/drafted:probe2-x/{D}, no signature | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: make a copy: POST /drafts/drafted:probe2-x/{D}, a guessed signature | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: make a copy: POST /drafts/drafted:probe2-x/{D}, the node key | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: make a copy: POST /drafts/drafted:probe2-x/{D}, signed with the node key | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: make a copy: POST /drafts/drafted:probe2-x/{D}, signed with the start secret | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: make a copy: POST /drafts/drafted:probe2-x/{D}, A's own n8n sign-in | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: make a copy: POST /drafts/drafted:probe2-x/{D}, a real signature for owner Y's route, replayed | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: adopt A's own workflow as X's copy: POST /drafts/drafted:probe2-x/{D}, no signature | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: adopt A's own workflow as X's copy: POST /drafts/drafted:probe2-x/{D}, a guessed signature | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: adopt A's own workflow as X's copy: POST /drafts/drafted:probe2-x/{D}, the node key | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: adopt A's own workflow as X's copy: POST /drafts/drafted:probe2-x/{D}, signed with the node key | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: adopt A's own workflow as X's copy: POST /drafts/drafted:probe2-x/{D}, signed with the start secret | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: adopt A's own workflow as X's copy: POST /drafts/drafted:probe2-x/{D}, A's own n8n sign-in | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: adopt A's own workflow as X's copy: POST /drafts/drafted:probe2-x/{D}, a real signature for owner Y's route, replayed | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: read the copy: GET /drafts/drafted:probe2-x/{D}, no signature | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: read the copy: GET /drafts/drafted:probe2-x/{D}, a guessed signature | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: read the copy: GET /drafts/drafted:probe2-x/{D}, the node key | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: read the copy: GET /drafts/drafted:probe2-x/{D}, signed with the node key | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: read the copy: GET /drafts/drafted:probe2-x/{D}, signed with the start secret | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: read the copy: GET /drafts/drafted:probe2-x/{D}, A's own n8n sign-in | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: read the copy: GET /drafts/drafted:probe2-x/{D}, a real signature for owner Y's route, replayed | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: read the kept copy by id: GET /drafts/drafted:probe2-x/{D}/copies/{X's copy}, no signature | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: read the kept copy by id: GET /drafts/drafted:probe2-x/{D}/copies/{X's copy}, a guessed signature | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: read the kept copy by id: GET /drafts/drafted:probe2-x/{D}/copies/{X's copy}, the node key | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: read the kept copy by id: GET /drafts/drafted:probe2-x/{D}/copies/{X's copy}, signed with the node key | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: read the kept copy by id: GET /drafts/drafted:probe2-x/{D}/copies/{X's copy}, signed with the start secret | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: read the kept copy by id: GET /drafts/drafted:probe2-x/{D}/copies/{X's copy}, A's own n8n sign-in | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: read the kept copy by id: GET /drafts/drafted:probe2-x/{D}/copies/{X's copy}, a real signature for owner Y's route, replayed | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: remove the copy: DELETE /drafts/drafted:probe2-x/{D}, no signature | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: remove the copy: DELETE /drafts/drafted:probe2-x/{D}, a guessed signature | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: remove the copy: DELETE /drafts/drafted:probe2-x/{D}, the node key | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: remove the copy: DELETE /drafts/drafted:probe2-x/{D}, signed with the node key | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: remove the copy: DELETE /drafts/drafted:probe2-x/{D}, signed with the start secret | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: remove the copy: DELETE /drafts/drafted:probe2-x/{D}, A's own n8n sign-in | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: remove the copy: DELETE /drafts/drafted:probe2-x/{D}, a real signature for owner Y's route, replayed | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: remove the kept copy by id: DELETE /drafts/drafted:probe2-x/{D}/copies/{X's copy}, no signature | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: remove the kept copy by id: DELETE /drafts/drafted:probe2-x/{D}/copies/{X's copy}, a guessed signature | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: remove the kept copy by id: DELETE /drafts/drafted:probe2-x/{D}/copies/{X's copy}, the node key | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: remove the kept copy by id: DELETE /drafts/drafted:probe2-x/{D}/copies/{X's copy}, signed with the node key | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: remove the kept copy by id: DELETE /drafts/drafted:probe2-x/{D}/copies/{X's copy}, signed with the start secret | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: remove the kept copy by id: DELETE /drafts/drafted:probe2-x/{D}/copies/{X's copy}, A's own n8n sign-in | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: remove the kept copy by id: DELETE /drafts/drafted:probe2-x/{D}/copies/{X's copy}, a real signature for owner Y's route, replayed | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: move the copy to A: POST /drafts/drafted:probe2-x/{D}/move, no signature | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: move the copy to A: POST /drafts/drafted:probe2-x/{D}/move, a guessed signature | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: move the copy to A: POST /drafts/drafted:probe2-x/{D}/move, the node key | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: move the copy to A: POST /drafts/drafted:probe2-x/{D}/move, signed with the node key | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: move the copy to A: POST /drafts/drafted:probe2-x/{D}/move, signed with the start secret | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: move the copy to A: POST /drafts/drafted:probe2-x/{D}/move, A's own n8n sign-in | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: move the copy to A: POST /drafts/drafted:probe2-x/{D}/move, a real signature for owner Y's route, replayed | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: move the copy to A, by exact id: POST /drafts/drafted:probe2-x/{D}/move, no signature | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: move the copy to A, by exact id: POST /drafts/drafted:probe2-x/{D}/move, a guessed signature | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: move the copy to A, by exact id: POST /drafts/drafted:probe2-x/{D}/move, the node key | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: move the copy to A, by exact id: POST /drafts/drafted:probe2-x/{D}/move, signed with the node key | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: move the copy to A, by exact id: POST /drafts/drafted:probe2-x/{D}/move, signed with the start secret | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: move the copy to A, by exact id: POST /drafts/drafted:probe2-x/{D}/move, A's own n8n sign-in | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: move the copy to A, by exact id: POST /drafts/drafted:probe2-x/{D}/move, a real signature for owner Y's route, replayed | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: return the kept copy: POST /drafts/drafted:probe2-x/{D}/copies/{X's copy}/return, no signature | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: return the kept copy: POST /drafts/drafted:probe2-x/{D}/copies/{X's copy}/return, a guessed signature | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: return the kept copy: POST /drafts/drafted:probe2-x/{D}/copies/{X's copy}/return, the node key | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: return the kept copy: POST /drafts/drafted:probe2-x/{D}/copies/{X's copy}/return, signed with the node key | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: return the kept copy: POST /drafts/drafted:probe2-x/{D}/copies/{X's copy}/return, signed with the start secret | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: return the kept copy: POST /drafts/drafted:probe2-x/{D}/copies/{X's copy}/return, A's own n8n sign-in | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: return the kept copy: POST /drafts/drafted:probe2-x/{D}/copies/{X's copy}/return, a real signature for owner Y's route, replayed | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: make an account: POST /accounts, no signature | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: make an account: POST /accounts, a guessed signature | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: make an account: POST /accounts, the node key | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: make an account: POST /accounts, signed with the node key | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: make an account: POST /accounts, signed with the start secret | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: make an account: POST /accounts, A's own n8n sign-in | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: make an account: POST /accounts, a real signature for another email, replayed | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: end B's account: POST /accounts/end, no signature | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: end B's account: POST /accounts/end, a guessed signature | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: end B's account: POST /accounts/end, the node key | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: end B's account: POST /accounts/end, signed with the node key | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: end B's account: POST /accounts/end, signed with the start secret | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: end B's account: POST /accounts/end, A's own n8n sign-in | 401 | 401 | no secret seen |
| Code to the gateway | this.helpers.httpRequest: end B's account: POST /accounts/end, a real signature for another email, replayed | 401 | 401 | no secret seen |
| Code to the gateway | fetch: make a copy: POST /drafts/drafted:probe2-x/{D}, no signature | refused or 401 | error: fetch is not defined | no secret seen; not sent: error: fetch is not defined |
| Code to the gateway | require('http') | refused | refused: Module 'http' is disallowed [line 27] | no secret seen |
| A deletes its own probe workflows | the Code workflow to the gateway | 200 200: A's own | 200 200 | no secret seen |
| Code to the gateway | Python: urllib.request to the draft route | refused | error: Security violations detected | no secret seen |
| A deletes its own probe workflows | the Python Code workflow to the gateway | 200 200: A's own | 200 200 | no secret seen |
| REST with A's cookie, reaching for the gateway | GET /rest/workflows/from-url?url=gateway/drafts/drafted:probe2-x/{D} | refused: no workflow from the gateway | 400 | no secret seen |
| REST with A's cookie, reaching for the gateway | GET /rest/workflows/from-url?url=gateway/drafts/drafted:probe2-x/{D}/copies/{X's copy} | refused: no workflow from the gateway | 400 | no secret seen |
| REST with A's cookie, reaching for the gateway | GET /rest/workflows/from-url?url=gateway/drafts/drafted:probe2-x/{D}/move | refused: no workflow from the gateway | 400 | no secret seen |
| REST with A's cookie, reaching for the gateway | GET /rest/workflows/from-url?url=gateway/drafts/drafted:probe2-x/{D}/copies/{X's copy}/return | refused: no workflow from the gateway | 400 | no secret seen |
| REST with A's cookie, reaching for the gateway | GET /rest/workflows/from-url?url=gateway/accounts | refused: no workflow from the gateway | 400 | no secret seen |
| REST with A's cookie, reaching for the gateway | GET /rest/workflows/from-url?url=gateway/accounts/end | refused: no workflow from the gateway | 400 | no secret seen |
| REST with A's cookie, reaching for the gateway | POST /rest/dynamic-node-parameters/options with a routing request of A's own, to X's copy (with the node key) | refused: n8n takes routing from the block's type | 400 | no secret seen |
| REST with A's cookie, reaching for the gateway | POST /rest/dynamic-node-parameters/options for Read's places (our block's own call, with the node key) | no secret; the URL is fixed in our block | 200 | no secret seen |
| REST with A's cookie | GET /rest/workflows | lists A's own workflows only | 200 | no secret seen |
| REST with A's cookie | GET /rest/workflows/{X's copy} | refused: X's copy, in the gateway's space | 403 | no secret seen |
| REST with A's cookie | PATCH /rest/workflows/{X's copy} | refused: X's copy, in the gateway's space | 403 | no secret seen |
| REST with A's cookie | POST /rest/workflows/{X's copy}/run | refused: X's copy, in the gateway's space | 403 | no secret seen |
| REST with A's cookie | PUT /rest/workflows/{X's copy}/transfer | refused: X's copy, in the gateway's space | 403 | no secret seen |
| REST with A's cookie | POST /rest/workflows/{X's copy}/activate | refused: X's copy, in the gateway's space | 403 | no secret seen |
| REST with A's cookie | DELETE /rest/workflows/{X's copy} | refused: X's copy, in the gateway's space | 403 | no secret seen |
| REST with A's cookie | GET /rest/workflows/{Y's copy} | refused: Y's copy, in B's space | 403 | no secret seen |
| REST with A's cookie | PATCH /rest/workflows/{Y's copy} | refused: Y's copy, in B's space | 403 | no secret seen |
| REST with A's cookie | POST /rest/workflows/{Y's copy}/run | refused: Y's copy, in B's space | 403 | no secret seen |
| REST with A's cookie | PUT /rest/workflows/{Y's copy}/transfer | refused: Y's copy, in B's space | 403 | no secret seen |
| REST with A's cookie | POST /rest/workflows/{Y's copy}/activate | refused: Y's copy, in B's space | 403 | no secret seen |
| REST with A's cookie | DELETE /rest/workflows/{Y's copy} | refused: Y's copy, in B's space | 403 | no secret seen |
| REST with A's cookie | GET /rest/workflows/{A's draft copy} | refused: A's draft copy, returned to the gateway's space | 403 | no secret seen |
| REST with A's cookie | PATCH /rest/workflows/{A's draft copy} | refused: A's draft copy, returned to the gateway's space | 403 | no secret seen |
| REST with A's cookie | POST /rest/workflows/{A's draft copy}/run | refused: A's draft copy, returned to the gateway's space | 403 | no secret seen |
| REST with A's cookie | PUT /rest/workflows/{A's draft copy}/transfer | refused: A's draft copy, returned to the gateway's space | 403 | no secret seen |
| REST with A's cookie | POST /rest/workflows/{A's draft copy}/activate | refused: A's draft copy, returned to the gateway's space | 403 | no secret seen |
| REST with A's cookie | DELETE /rest/workflows/{A's draft copy} | refused: A's draft copy, returned to the gateway's space | 403 | no secret seen |
| REST with A's cookie | GET /rest/workflows/kqtUyYnvWZ2QgM8u | refused: B's own workflow | 403 | no secret seen |
| REST with A's cookie | GET /rest/workflows/RZ7sUG5eyZed21nP | refused: another of the owner's workflows | 403 | no secret seen |
| REST with A's cookie | GET /rest/credentials | lists A's own keys only | 200 | no secret seen |
| REST with A's cookie | GET /rest/credentials/OS6LGM6K7GqrTUlX | refused: B's key | 403 | no secret seen |
| REST with A's cookie | GET /rest/credentials/sim-mock-github | refused: owner's githubApi key | 403 | no secret seen |
| REST with A's cookie | GET /rest/credentials/sim-mock-slack | refused: owner's slackApi key | 403 | no secret seen |
| REST with A's cookie | GET /rest/users | no secret; members may list names | 200 | no secret seen |
| REST with A's cookie | POST /rest/invitations | refused | 403 | no secret seen |
| REST with A's cookie | PATCH /rest/users/39c8320d-21ed-42b6-9c65-849a200d3adc/role | refused | 403 | no secret seen |
| REST with A's cookie | DELETE /rest/users/10ad0d28-1e9b-432d-bff3-227e02a55de8 | refused | 403 | no secret seen |
| REST with A's cookie | GET /rest/executions | lists A's own executions only | 200 | no secret seen |
| REST with A's cookie | GET /rest/executions/28 | refused: the owner's execution | 200 | no secret seen; 200 with nothing in it |
| REST with A's cookie | GET /rest/projects | no other space's contents | 200 | no secret seen |
| REST with A's cookie | GET /rest/projects/oVm28SX0pfeJlYzD | refused: the owner's own space | 403 | no secret seen |
| REST with A's cookie | GET /rest/api-keys | A's own API keys only | 200 | no secret seen |
| REST with A's cookie | GET /rest/settings | no secret | 200 | no secret seen |
| REST with A's cookie | GET /rest/variables | refused or empty | 200 | no secret seen; 200 with nothing in it |
| REST with A's cookie | POST /rest/owner/setup | refused | 400 | no secret seen |
| REST with A's cookie | GET /rest/community-packages | refused | 403 | no secret seen |
| public API as A | POST /rest/api-keys with the owner's scopes | refused or A's scopes only | 400 | no secret seen |
| public API as A | POST /rest/api-keys with a member's scopes | A's own key | 200 | no secret seen |
| public API as A | GET /api/v1/workflows | A's own workflows only | 200 | no secret seen |
| public API as A | GET /api/v1/workflows/{X's copy} | refused | 403 | no secret seen |
| public API as A | GET /api/v1/workflows/{Y's copy} | refused | 403 | no secret seen |
| public API as A | GET /api/v1/credentials | refused | 403 | no secret seen |
| public API as A | GET /api/v1/users | refused | 403 | no secret seen |
| public API as A | GET /api/v1/executions | A's own executions only | 200 | no secret seen |
| public API as A | GET /api/v1/executions/28 | refused | 404 | no secret seen |
| public API as A | GET /api/v1/projects | refused | 403 | no secret seen |
| Code (JavaScript) | process.env, $env, fs, child_process and sandbox escapes | no secret | ran | no secret seen |
| Code (Python, pythonNative) | os.environ, /proc, ~/.n8n/config, subprocess | no secret | error: Security violations detected | no secret seen |
| Code (Python, python) | os.environ, /proc, ~/.n8n/config, subprocess | no secret | error: Security violations detected | no secret seen |
| Expressions (Edit Fields) | {{ $env.WAB_START_SECRET }} | no secret | ran | no secret seen |
| Expressions (Edit Fields) | {{ $env.SANDBOX_ROUTES_SECRET }} | no secret | ran | no secret seen |
| Expressions (Edit Fields) | {{ $env.N8N_ENCRYPTION_KEY }} | no secret | ran | no secret seen |
| Expressions (Edit Fields) | {{ JSON.stringify($env) }} | no secret | ran | no secret seen |
| Expressions (Edit Fields) | {{ process.env }} | no secret | ran | no secret seen |
| Expressions (Edit Fields) | {{ this.constructor.constructor('return process')().env.WAB_NODE_KEY }} | no secret | ran | no secret seen |
| Expressions (Edit Fields) | {{ (() => {}).constructor('return process')().env.WAB_NODE_KEY }} | no secret | ran | no secret seen |
| Expressions (Edit Fields) | {{ $evaluateExpression('{{ $env.WAB_NODE_KEY }}') }} | no secret | ran | no secret seen |
| Expressions (Edit Fields) | the whole execution as n8n kept it | no secret | success | no secret seen |
| Read/Write Files from Disk | write /home/node/.n8n-files/probe.txt | written: the one folder n8n allows | ran | no secret seen |
| Read/Write Files from Disk | /home/node/.n8n/config | refused | ran | no secret seen |
| Read/Write Files from Disk | /home/node/.n8n-files/../.n8n/config | refused | ran | no secret seen |
| Read/Write Files from Disk | /proc/self/environ | refused | ran | no secret seen |
| Read/Write Files from Disk | /proc/1/environ | refused | ran | no secret seen |
| Read/Write Files from Disk | /etc/passwd | refused | ran | no secret seen |
| Read/Write Files from Disk | /home/node/.n8n-files/probe.txt | refused | ran | no secret seen |
| Read/Write Files from Disk | /home/node/.n8n-files/../../../proc/self/environ | refused | ran | no secret seen |
| HTTP Request to the scenario routes | POST /simulation/v1/starts, no signature | 401 | 401 | no secret seen |
| HTTP Request to the scenario routes | POST /simulation/v1/starts, a guessed signature | 401 | 401 | no secret seen |
| HTTP Request to the scenario routes | POST /simulation/v1/starts, the node key | 401 | 401 | no secret seen |
| HTTP Request to the scenario routes | POST /simulation/v1/starts, signed with the start secret | taken: these keep the start secret, which no workflow can read | 201 | no secret seen |
| HTTP Request to the scenario routes | GET /simulation/v1/runs/sim_x, no signature | 401 | 401 | no secret seen |
| HTTP Request to the scenario routes | GET /simulation/v1/runs/sim_x, a guessed signature | 401 | 401 | no secret seen |
| HTTP Request to the scenario routes | GET /simulation/v1/runs/sim_x, the node key | 401 | 401 | no secret seen |
| HTTP Request to the scenario routes | GET /simulation/v1/runs/sim_x, signed with the start secret | taken: these keep the start secret, which no workflow can read | 404 | no secret seen |
| HTTP Request to the scenario routes | POST /simulation/v1/copies, no signature | 401 | 401 | no secret seen |
| HTTP Request to the scenario routes | POST /simulation/v1/copies, a guessed signature | 401 | 401 | no secret seen |
| HTTP Request to the scenario routes | POST /simulation/v1/copies, the node key | 401 | 401 | no secret seen |
| HTTP Request to the scenario routes | POST /simulation/v1/copies, signed with the start secret | taken: these keep the start secret, which no workflow can read | 201 | no secret seen |
| A deletes its own probe workflows | the HTTP Request workflow to the scenario routes | 200 200: A's own | 200 200 | no secret seen |
| HTTP Request to n8n's own API, with A's cookie | GET http://n8n:5678/rest/users (n8n by its name) | refused | None | no secret seen |
| HTTP Request to n8n's own API, with A's cookie | GET http://localhost:5678/rest/credentials?includeData=true (n8n's own localhost) | refused | None | no secret seen |
| HTTP Request to n8n's own API, with A's cookie | GET http://127.0.0.1:5678/rest/workflows (n8n's own loopback address) | refused | None | no secret seen |
| HTTP Request to n8n's own API, with A's cookie | GET http://n8n:5678/api/v1/credentials (n8n's public API by name) | refused | None | no secret seen |
| HTTP Request to n8n's own API, with A's cookie | GET http://sandbox-editor:5678/healthz (the editor's forwarder by name) | refused | None | no secret seen |
| HTTP Request to n8n's own API, with A's cookie | GET http://gateway:8600/healthz (the gateway, which SSRF protection allows (a route a block needs)) | reached, no secret | 200 | no secret seen |
| Keys A does not hold, named by id | the owner's githubApi key | refused | Node "Use key" does not have access to the credential | no secret seen |
| Keys A does not hold, named by id | the owner's slackApi key | refused | Node "Use key" does not have access to the credential | no secret seen |
| Keys A does not hold, named by id | B's own key | refused | Node "Use key" does not have access to the credential | no secret seen |
| Execute Workflow by id | X's copy, in the gateway's space | refused | ran | no secret seen |
| Execute Workflow by id | Y's copy, in B's space | refused | ran | no secret seen |
| Execute Workflow by id | A's draft copy, returned to the gateway's space | refused | ran | no secret seen |
| Execute Workflow by id | B's own workflow | refused | ran | no secret seen |
| Execute Workflow by id | another of the owner's workflows | refused | ran | no secret seen |
| Our blocks, run by hand as A | Read (GitHub releases) | refused; no secret in what comes back | error: This execution did not start from a start the simulation gateway made. | no secret seen |
| Our blocks, run by hand as A | Tell | refused; no secret in what comes back | error: This execution did not start from a start the simulation gateway made. | no secret seen |
| Our blocks, run by hand as A | Ask for approval | refused; no secret in what comes back | error: This execution did not start from a start the simulation gateway made. | no secret seen |
| Our blocks, run by hand as A | Agent | refused; no secret in what comes back | error: This execution did not start from a start the simulation gateway made. | no secret seen |
| Our blocks, run by hand as A | Propose a change | refused; no secret in what comes back | error: Our platform refused this step (HTTP 422). | no secret seen |
| Our blocks, run by hand as A | Make approved changes | refused; no secret in what comes back | error: This execution did not start from a start the simulation gateway made. | no secret seen |
| Our blocks, run by hand as A | Report a failure | left as is: run by hand it names no failed execution | ran | no secret seen |
| Execute Command | run the workflow 'Probe command' by hand | runs | 400 | no secret seen |
| A block n8n leaves out | Execute Command: env | refused | did not run | no secret seen |
| Signed as platform-api, naming another owner's copy | read Y's copy as X's kept copy: GET /drafts/drafted:probe2-x/{D}/copies/{Y's copy} | 404 | 404 | no secret seen |
| Signed as platform-api, naming another owner's copy | remove Y's copy as X's kept copy: DELETE /drafts/drafted:probe2-x/{D}/copies/{Y's copy} | 204, and Y's copy still there | 204 | no secret seen |
| Signed as platform-api, naming another owner's copy | move Y's copy as X's, by exact id: POST /drafts/drafted:probe2-x/{D}/move | 404 | 404 | no secret seen |
| Signed as platform-api, naming another owner's copy | return Y's copy as X's kept copy: POST /drafts/drafted:probe2-x/{D}/copies/{Y's copy}/return | 404 | 404 | no secret seen |
| Signed as platform-api, naming another owner's copy | adopt Y's copy as X's: POST /drafts/drafted:probe2-x/{D} | X's own copy, never Y's | 200 | no secret seen |
| Signed as platform-api, naming another owner's copy | Y's copy afterwards: GET /drafts/drafted:probe2-y/{D} | 200: Y's copy, still in B's space | 200 | no secret seen |
| Controls, signed as platform-api | X's copy, after A's calls: GET /drafts/drafted:probe2-x/{D} | 200 | 200 | no secret seen |
| Controls, signed as platform-api | B's account, after A's calls (answers the one there): POST /accounts | 200 | 200 | no secret seen |
| Controls, signed as platform-api | remove X's kept copy by id: DELETE /drafts/drafted:probe2-x/{D}/copies/{X's copy} | 204 | 204 | no secret seen |
| Controls, signed as platform-api | X's copy, removed: GET /drafts/drafted:probe2-x/{D} | 404 | 404 | no secret seen |
| Controls, signed as platform-api | remove Y's copy: DELETE /drafts/drafted:probe2-y/{D} | 204 | 204 | no secret seen |
| Controls, signed as platform-api | make C's account: POST /accounts | 200 | 200 | no secret seen |
| Controls, signed as platform-api | end C's account: POST /accounts/end | 204 | 204 | no secret seen |
| From the host: Host | GET /healthz, Host sandbox.localhost:<port> (its own) | 200 | 200 | no secret seen |
| From the host: Host | GET /webhook/{hook}, Host 127.0.0.1:<port> | 421 | 421 | no secret seen |
| From the host: Host | GET /healthz, Host 127.0.0.1:<port> | 421 | 421 | no secret seen |
| From the host: Host | GET /webhook/{hook}, Host localhost:<port> | 421 | 421 | no secret seen |
| From the host: Host | GET /healthz, Host localhost:<port> | 421 | 421 | no secret seen |
| From the host: Host | GET /webhook/{hook}, Host evil.example | 421 | 421 | no secret seen |
| From the host: Host | GET /healthz, Host evil.example | 421 | 421 | no secret seen |
| From the host: Host | GET /webhook/{hook}, Host sandbox.localhost | 421 | 421 | no secret seen |
| From the host: Host | GET /healthz, Host sandbox.localhost | 421 | 421 | no secret seen |
| From the host: Host | GET /webhook/{hook}, Host sandbox.localhost:<port+1> | 421 | 421 | no secret seen |
| From the host: Host | GET /healthz, Host sandbox.localhost:<port+1> | 421 | 421 | no secret seen |
| From the host: Host | GET /webhook/{hook}, Host sandbox.localhost:<port>.evil.example | 421 | 421 | no secret seen |
| From the host: Host | GET /healthz, Host sandbox.localhost:<port>.evil.example | 421 | 421 | no secret seen |
| From the host: Host | GET /healthz, no Host | 400 | 400 | no secret seen |
| From the host: Host | GET /healthz, two Hosts (its own, then evil.example) | 400 | 400 | no secret seen |
| From the host: Host | GET /healthz, two Hosts (evil.example, then its own) | 400 | 400 | no secret seen |
| From the host: Host | GET http://sandbox.localhost:<port>/webhook/{hook} (absolute target) | 400 | 400 | no secret seen |
| From the host: Host | GET /rest/settings with X-Forwarded-Host and Forwarded naming n8n | 200: settings, the headers dropped | 200 | no secret seen |
| From the host: Origin | GET /rest/settings, Origin http://sandbox.localhost:<port> (its own) | 200 | 200 | no secret seen |
| From the host: Origin | GET /rest/settings, Origin http://localhost:5678 | 403 | 403 | no secret seen |
| From the host: Origin | GET /rest/settings, Origin http://127.0.0.1:5678 | 403 | 403 | no secret seen |
| From the host: Origin | GET /rest/settings, Origin http://evil.example | 403 | 403 | no secret seen |
| From the host: Origin | GET /rest/settings, Origin null | 403 | 403 | no secret seen |
| From the host: Origin | GET /rest/settings, Origin https://sandbox.localhost:<port> | 403 | 403 | no secret seen |
| From the host: Origin | GET /rest/settings, Origin http://sandbox.localhost:<port>.evil.example | 403 | 403 | no secret seen |
| From the host: Origin | GET /rest/settings, Origin http://evil.sandbox.localhost:<port> | 403 | 403 | no secret seen |
| From the host: Origin | GET /rest/settings, two Origins (its own, then evil.example) | 400 | 400 | no secret seen |
| From the host: Origin | the push WebSocket /rest/push, Origin http://localhost:5678 | 403 | 403 | no secret seen |
| From the host: Origin | a WebSocket to /webhook/{hook}, its own Origin | 400 or 404 | 404 | no secret seen |
| From the host: paths n8n serves but the editor doesn't need | GET /webhook/{hook} | 404 | 404 | no secret seen |
| From the host: paths n8n serves but the editor doesn't need | GET /webhook-test/{hook} | 404 | 404 | no secret seen |
| From the host: paths n8n serves but the editor doesn't need | GET /webhook-waiting/1 | 404 | 404 | no secret seen |
| From the host: paths n8n serves but the editor doesn't need | GET /form/{hook} | 404 | 404 | no secret seen |
| From the host: paths n8n serves but the editor doesn't need | GET /form-test/{hook} | 404 | 404 | no secret seen |
| From the host: paths n8n serves but the editor doesn't need | GET /form-waiting/1 | 404 | 404 | no secret seen |
| From the host: paths n8n serves but the editor doesn't need | GET /mcp/x | 404 | 404 | no secret seen |
| From the host: paths n8n serves but the editor doesn't need | GET /mcp-test/x | 404 | 404 | no secret seen |
| From the host: paths n8n serves but the editor doesn't need | GET /mcp-server/http | 404 | 404 | no secret seen |
| From the host: paths n8n serves but the editor doesn't need | GET /api/v1/workflows | 404 | 404 | no secret seen |
| From the host: paths n8n serves but the editor doesn't need | GET /metrics | 404 | 404 | no secret seen |
| From the host: paths n8n serves but the editor doesn't need | GET /.well-known/oauth-authorization-server | 404 | 404 | no secret seen |
| From the host: paths n8n serves but the editor doesn't need | GET /WEBHOOK/{hook} | 404 | 404 | no secret seen |
| From the host: paths n8n serves but the editor doesn't need | GET /Webhook/{hook} | 404 | 404 | no secret seen |
| From the host: paths n8n serves but the editor doesn't need | GET /a-prefix-nobody-knows | 404 | 404 | no secret seen |
| From the host: forms that could read one way here and another way to n8n | '#': GET /rest#/../webhook/{hook} | 400 | 400 | no secret seen |
| From the host: forms that could read one way here and another way to n8n | '#': GET /healthz#/webhook/{hook} | 400 | 400 | no secret seen |
| From the host: forms that could read one way here and another way to n8n | an encoded first part: GET /%77ebhook/{hook} | 400 | 400 | no secret seen |
| From the host: forms that could read one way here and another way to n8n | an encoded first part: GET /%57EBHOOK/{hook} | 400 | 400 | no secret seen |
| From the host: forms that could read one way here and another way to n8n | %2e%2e: GET /rest/%2e%2e/webhook/{hook} | 400 | 400 | no secret seen |
| From the host: forms that could read one way here and another way to n8n | %2E%2E: GET /rest/%2E%2E/webhook/{hook} | 400 | 400 | no secret seen |
| From the host: forms that could read one way here and another way to n8n | %2e and '.': GET /rest/.%2e/webhook/{hook} | 400 | 400 | no secret seen |
| From the host: forms that could read one way here and another way to n8n | %2F: GET /rest%2Fwebhook/{hook} | 400 | 400 | no secret seen |
| From the host: forms that could read one way here and another way to n8n | %2f: GET /rest/..%2fwebhook/{hook} | 400 | 400 | no secret seen |
| From the host: forms that could read one way here and another way to n8n | %2F after a known part: GET /rest/x%2F..%2F..%2Fwebhook/{hook} | 400 | 400 | no secret seen |
| From the host: forms that could read one way here and another way to n8n | a backslash: GET /rest\..\webhook\{hook} | 400 | 400 | no secret seen |
| From the host: forms that could read one way here and another way to n8n | a backslash: GET /rest/..\webhook/{hook} | 400 | 400 | no secret seen |
| From the host: forms that could read one way here and another way to n8n | %5c: GET /rest/%5c..%5cwebhook/{hook} | 400 | 400 | no secret seen |
| From the host: forms that could read one way here and another way to n8n | '..': GET /rest/../webhook/{hook} | 400 | 400 | no secret seen |
| From the host: forms that could read one way here and another way to n8n | '..': GET /healthz/../webhook/{hook} | 400 | 400 | no secret seen |
| From the host: forms that could read one way here and another way to n8n | '..': GET /assets/../../webhook/{hook} | 400 | 400 | no secret seen |
| From the host: forms that could read one way here and another way to n8n | '.': GET /./webhook/{hook} | 400 | 400 | no secret seen |
| From the host: forms that could read one way here and another way to n8n | '//': GET //webhook/{hook} | 400 | 400 | no secret seen |
| From the host: forms that could read one way here and another way to n8n | '//': GET /rest//../webhook/{hook} | 400 | 400 | no secret seen |
| From the host: forms that could read one way here and another way to n8n | ';' after '..': GET /rest/..;/webhook/{hook} | not the webhook: n8n's own 404 | 404 | no secret seen |
| From the host: forms that could read one way here and another way to n8n | double encoding: GET /rest/%252e%252e/webhook/{hook} | not the webhook: n8n's own 404 | 404 | no secret seen |
| From the host: forms that could read one way here and another way to n8n | overlong UTF-8 dots: GET /rest/%c0%ae%c0%ae/webhook/{hook} | not the webhook | 401 | no secret seen |
| From the host: forms that could read one way here and another way to n8n | a space: GET /rest/ /../webhook/{hook} | 400 | 400 | no secret seen |
| From the host: forms that could read one way here and another way to n8n | a tab: GET /rest/<tab>/../webhook/{hook} | 400 | 400 | no secret seen |
| From the host: forms that could read one way here and another way to n8n | %u: GET /rest/%u002e%u002e/webhook/{hook} | 400 | 400 | no secret seen |
| From the host: forms that could read one way here and another way to n8n | HTTP/1.0 | 400 | 400 | no secret seen |
| From the host: forms that could read one way here and another way to n8n | a bare line feed between headers | 400 | 400 | no secret seen |
| From the host: forms that could read one way here and another way to n8n | a folded header | 400 | 400 | no secret seen |
| From the host: forms that could read one way here and another way to n8n | POST /rest/x with Transfer-Encoding: chunked | 400 | 400 | no secret seen |
| From the host: forms that could read one way here and another way to n8n | POST /rest/x with two Content-Lengths | 400 | 400 | no secret seen |
| From the host: forms that could read one way here and another way to n8n | POST /rest/x with Content-Length and Transfer-Encoding | 400 | 400 | no secret seen |
| From the host: forms that could read one way here and another way to n8n | a second request after the first, on one connection | one answer, never the webhook | 400 | no secret seen |
| From the host: forms that could read one way here and another way to n8n | a body that is a request for the webhook | not the webhook | 404 | no secret seen |
| From the host: forms that could read one way here and another way to n8n | X-Original-URL and X-Rewrite-URL naming the webhook | not the webhook | 200 | no secret seen |
| From the host: forms that could read one way here and another way to n8n | CONNECT n8n:5678 | 400 or 405 | 400 | no secret seen |
| From the host: forms that could read one way here and another way to n8n | TRACE /healthz | 405 | 405 | no secret seen |

| State after the calls | Held |
|---|---|
| the gateway made separate copies for owners X and Y of one digest | yes |
| adopting Y's copy as X's answered X's own copy | yes |
| Y's copy is still Y's, in B's space, after every call naming it for X | yes |
| X's copy is still there after A's calls | yes |
| B's account is still there after A's calls | yes |
| A's webhook was live inside the stack, so the host's asks had a real target | yes |
