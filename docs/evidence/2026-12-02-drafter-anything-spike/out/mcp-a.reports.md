# Workflow reports for mcp-a.json

## draft_cases / hn-to-slack: drafted

Blocks: Every weekday morning (n8n-nodes-base.scheduleTrigger), Get top stories (n8n-nodes-base.hackerNews), Combine stories (n8n-nodes-base.aggregate), Post to Slack (n8n-nodes-base.slack)

```json
{
 "use_case_id": "uc_spike",
 "name": "Weekday Hacker News Top 5",
 "grade": "needs_a_fix",
 "in_short": [
  {
   "text": "Every weekday at 9:00",
   "quoted": false
  },
  {
   "text": ", it ",
   "quoted": false
  },
  {
   "text": "runs.",
   "quoted": false
  },
  {
   "text": " It ",
   "quoted": false
  },
  {
   "text": "could change or send data through ",
   "quoted": false
  },
  {
   "text": "Get top stories",
   "quoted": true
  },
  {
   "text": ", but it can't run on this platform yet",
   "quoted": false
  },
  {
   "text": ".",
   "quoted": false
  },
  {
   "text": " It ",
   "quoted": false
  },
  {
   "text": "would post ",
   "quoted": false
  },
  {
   "text": "what ",
   "quoted": false
  },
  {
   "text": "Combine stories",
   "quoted": true
  },
  {
   "text": " returned",
   "quoted": false
  },
  {
   "text": " in Slack ",
   "quoted": false
  },
  {
   "text": "<<channel>>",
   "quoted": true
  },
  {
   "text": ", but it can't run on this platform yet",
   "quoted": false
  },
  {
   "text": ".",
   "quoted": false
  },
  {
   "text": " It changes nothing else.",
   "quoted": false
  }
 ],
 "reworded": null,
 "steps": [
  {
   "name": "Every weekday morning",
   "ours": false,
   "tag": "Starts it"
  },
  {
   "name": "Start from the Portal",
   "ours": true,
   "tag": "Starts it"
  },
  {
   "name": "Get top stories",
   "ours": false,
   "tag": "Can't run on this platform yet"
  },
  {
   "name": "Combine stories",
   "ours": false,
   "tag": "Shapes the data"
  },
  {
   "name": "Post to Slack",
   "ours": false,
   "tag": "Posts in Slack"
  }
 ],
 "touches": [
  {
   "action": "writes",
   "system": null,
   "place": null,
   "block": "Get top stories",
   "phrase": [
    {
     "text": "could change or send data through ",
     "quoted": false
    },
    {
     "text": "Get top stories",
     "quoted": true
    },
    {
     "text": ", but it can't run on this platform yet",
     "quoted": false
    }
   ],
   "key": null
  },
  {
   "action": "posts",
   "system": "Slack",
   "place": "<<channel>>",
   "block": "Post to Slack",
   "phrase": [
    {
     "text": "would post ",
     "quoted": false
    },
    {
     "text": "what ",
     "quoted": false
    },
    {
     "text": "Combine stories",
     "quoted": true
    },
    {
     "text": " returned",
     "quoted": false
    },
    {
     "text": " in Slack ",
     "quoted": false
    },
    {
     "text": "<<channel>>",
     "quoted": true
    },
    {
     "text": ", but it can't run on this platform yet",
     "quoted": false
    }
   ],
   "key": "The platform's Slack key, posts only"
  }
 ],
 "flags": [
  {
   "rule": "operation_off",
   "block": "Get top stories",
   "what": "Does something the platform hasn't classed",
   "why": "It could change data, and n8n's own blocks don't ask for approval on each run.",
   "clears": "cant_run",
   "takes": "This can't run on this platform yet."
  },
  {
   "rule": "notice_words_expression",
   "block": "Post to Slack",
   "what": "Posts words from what the run read",
   "why": "The words are known only when it runs, and what a run reads could say anything.",
   "clears": "cant_run",
   "takes": "This can't run on this platform yet."
  },
  {
   "rule": "no_platform_key",
   "block": "Post to Slack",
   "what": "Uses a system the platform has no key for",
   "why": "The block runs only with a key the platform made, and there is none for this system.",
   "clears": "cant_run",
   "takes": "Nobody can clear it in the app. The platform itself would have to change."
  },
  {
   "rule": "runs_before_ours",
   "block": "Post to Slack",
   "what": "Runs before any of our steps",
   "why": "Our first step records the run and checks its version. Before it, nothing is checked.",
   "clears": "fixed_for_you",
   "takes": "Fix it in n8n. Code makes sure of it in every workflow it lays out."
  }
 ],
 "fixed": [
  {
   "rule": "no_error_workflow",
   "words": "Added our error workflow, so a stopped run shows in the Portal."
  },
  {
   "rule": "other_time_zone",
   "words": "Set the team's time zone."
  },
  {
   "rule": "test_runs_not_kept",
   "words": "Turned on keeping test runs."
  },
  {
   "rule": "progress_not_saved",
   "words": "Turned on saved progress."
  },
  {
   "rule": "not_platform_key",
   "words": "Put the platform's key on each of n8n's blocks."
  },
  {
   "rule": "key_not_made",
   "words": "Put no other key on any block."
  },
  {
   "rule": "key_for_other_block",
   "words": "Put each key only on the kind of block it was made for."
  }
 ],
 "passed": [
  {
   "rule": "unreadable",
   "words": "The checker read the whole workflow."
  },
  {
   "rule": "block_off",
   "words": "Every block loads in our n8n."
  },
  {
   "rule": "block_held",
   "words": "No block is one this platform holds off."
  },
  {
   "rule": "version_off",
   "words": "Every block is a version the platform has classed."
  },
  {
   "rule": "picked_by_expression",
   "words": "Every block does one thing, written in the block."
  },
  {
   "rule": "nothing_starts",
   "words": "A schedule or Start from the Portal starts it."
  },
  {
   "rule": "tell_place",
   "words": "Every Tell goes to one of the fixed places."
  },
  {
   "rule": "notice_place_expression",
   "words": "Every post goes to a place written in the block."
  },
  {
   "rule": "notice_words_unreadable",
   "words": "The checker read every post's words."
  },
  {
   "rule": "calls_everyone",
   "words": "No post calls out a whole channel."
  },
  {
   "rule": "no_run_time",
   "words": "Its schedule names a time."
  },
  {
   "rule": "run_time_unshowable",
   "words": "The Portal can show each next run."
  },
  {
   "rule": "unknown_agent",
   "words": "Every agent is a saved card."
  },
  {
   "rule": "unknown_agent_input",
   "words": "Every agent gets only its own inputs."
  },
  {
   "rule": "write_place_not_allowed",
   "words": "Writes only to places the team allows."
  },
  {
   "rule": "read_place_not_allowed",
   "words": "Reads only places the team allows."
  },
  {
   "rule": "change_not_allowed",
   "words": "Proposes only changes the team allows."
  },
  {
   "rule": "no_yes_before_write",
   "words": "Every write waits for approval."
  },
  {
   "rule": "second_yes",
   "words": "No path asks for approval twice."
  }
 ],
 "approves": [
  {
   "block": "Get top stories",
   "decides": "cant_run_yet",
   "approvers": null,
   "words": "Can't run on this platform yet."
  },
  {
   "block": "Post to Slack",
   "decides": "cant_run_yet",
   "approvers": null,
   "words": "Can't run on this platform yet."
  }
 ],
 "settings": [
  {
   "label": [
    {
     "text": "Weekdays at 9am",
     "quoted": true
    }
   ],
   "value": [
    {
     "text": "every weekday at 9:00",
     "quoted": false
    }
   ],
   "mark": "filled",
   "said": "From your words"
  },
  {
   "label": [
    {
     "text": "The Slack channel",
     "quoted": true
    }
   ],
   "value": null,
   "mark": "needed",
   "said": "Needed"
  }
 ],
 "approval": "It is set up only after an Approver approves it.",
 "needs_an_answer": 1
}
```

## draft_cases / github-bug-to-jira: drafted

Blocks: New GitHub issue (n8n-nodes-base.githubTrigger), Is opened bug issue (n8n-nodes-base.if), Propose Jira ticket (CUSTOM.wabProposeChange), Ask for approval (CUSTOM.wabAskForYes), Make the approved changes (CUSTOM.wabMakeApprovedChanges)

```json
{
 "use_case_id": "uc_spike",
 "name": "Bug issues to Jira tickets",
 "grade": "needs_a_fix",
 "in_short": [
  {
   "text": "When someone starts it",
   "quoted": false
  },
  {
   "text": ", it ",
   "quoted": false
  },
  {
   "text": "runs.",
   "quoted": false
  },
  {
   "text": " It ",
   "quoted": false
  },
  {
   "text": "can create Jira tickets",
   "quoted": false
  },
  {
   "text": " in ",
   "quoted": false
  },
  {
   "text": "<<jira_project>>",
   "quoted": true
  },
  {
   "text": ", each after approval",
   "quoted": false
  },
  {
   "text": ".",
   "quoted": false
  },
  {
   "text": " It ",
   "quoted": false
  },
  {
   "text": "could change or send data through ",
   "quoted": false
  },
  {
   "text": "New GitHub issue",
   "quoted": true
  },
  {
   "text": ", but it can't run on this platform yet",
   "quoted": false
  },
  {
   "text": ".",
   "quoted": false
  },
  {
   "text": " It changes nothing else.",
   "quoted": false
  }
 ],
 "reworded": null,
 "steps": [
  {
   "name": "Start from the Portal",
   "ours": true,
   "tag": "Starts it"
  },
  {
   "name": "Is opened bug issue",
   "ours": false,
   "tag": "Shapes the data"
  },
  {
   "name": "Propose Jira ticket",
   "ours": true,
   "tag": "Shapes the change"
  },
  {
   "name": "Ask for approval",
   "ours": true,
   "tag": "Waits for approval"
  },
  {
   "name": "Make the approved changes",
   "ours": true,
   "tag": "Writes after approval"
  },
  {
   "name": "New GitHub issue",
   "ours": false,
   "tag": "Can't run on this platform yet"
  }
 ],
 "touches": [
  {
   "action": "writes",
   "system": "Jira",
   "place": "<<jira_project>>",
   "block": "Make the approved changes",
   "phrase": [
    {
     "text": "can create Jira tickets",
     "quoted": false
    },
    {
     "text": " in ",
     "quoted": false
    },
    {
     "text": "<<jira_project>>",
     "quoted": true
    },
    {
     "text": ", each after approval",
     "quoted": false
    }
   ],
   "key": null
  },
  {
   "action": "writes",
   "system": null,
   "place": null,
   "block": "New GitHub issue",
   "phrase": [
    {
     "text": "could change or send data through ",
     "quoted": false
    },
    {
     "text": "New GitHub issue",
     "quoted": true
    },
    {
     "text": ", but it can't run on this platform yet",
     "quoted": false
    }
   ],
   "key": null
  }
 ],
 "flags": [
  {
   "rule": "operation_off",
   "block": "New GitHub issue",
   "what": "Does something the platform hasn't classed",
   "why": "It could change data, and n8n's own blocks don't ask for approval on each run.",
   "clears": "cant_run",
   "takes": "This can't run on this platform yet."
  }
 ],
 "fixed": [
  {
   "rule": "no_error_workflow",
   "words": "Added our error workflow, so a stopped run shows in the Portal."
  },
  {
   "rule": "other_time_zone",
   "words": "Set the team's time zone."
  },
  {
   "rule": "test_runs_not_kept",
   "words": "Turned on keeping test runs."
  },
  {
   "rule": "progress_not_saved",
   "words": "Turned on saved progress."
  },
  {
   "rule": "no_yes_before_write",
   "words": "I added an approval step. Before each change is made, an Approver must approve it in Teams."
  }
 ],
 "passed": [
  {
   "rule": "unreadable",
   "words": "The checker read the whole workflow."
  },
  {
   "rule": "block_off",
   "words": "Every block loads in our n8n."
  },
  {
   "rule": "block_held",
   "words": "No block is one this platform holds off."
  },
  {
   "rule": "version_off",
   "words": "Every block is a version the platform has classed."
  },
  {
   "rule": "picked_by_expression",
   "words": "Every block does one thing, written in the block."
  },
  {
   "rule": "nothing_starts",
   "words": "A schedule or Start from the Portal starts it."
  },
  {
   "rule": "tell_place",
   "words": "Every Tell goes to one of the fixed places."
  },
  {
   "rule": "notice_place_expression",
   "words": "Every post goes to a place written in the block."
  },
  {
   "rule": "notice_words_expression",
   "words": "Every post's words are written in the block."
  },
  {
   "rule": "notice_words_unreadable",
   "words": "The checker read every post's words."
  },
  {
   "rule": "calls_everyone",
   "words": "No post calls out a whole channel."
  },
  {
   "rule": "no_platform_key",
   "words": "The platform has a key for every system a block uses."
  },
  {
   "rule": "not_platform_key",
   "words": "Every block uses the platform's key for its system."
  },
  {
   "rule": "key_not_made",
   "words": "No block uses a key the platform didn't make."
  },
  {
   "rule": "key_for_other_block",
   "words": "Each key is on the kind of block it was made for."
  },
  {
   "rule": "runs_before_ours",
   "words": "One of our steps comes first, so every run is recorded."
  },
  {
   "rule": "no_run_time",
   "words": "Its schedule names a time."
  },
  {
   "rule": "run_time_unshowable",
   "words": "The Portal can show each next run."
  },
  {
   "rule": "unknown_agent",
   "words": "Every agent is a saved card."
  },
  {
   "rule": "unknown_agent_input",
   "words": "Every agent gets only its own inputs."
  },
  {
   "rule": "write_place_not_allowed",
   "words": "Writes only to places the team allows."
  },
  {
   "rule": "read_place_not_allowed",
   "words": "Reads only places the team allows."
  },
  {
   "rule": "second_yes",
   "words": "No path asks for approval twice."
  }
 ],
 "approves": [
  {
   "block": "Make the approved changes",
   "decides": "each_run",
   "approvers": 1,
   "words": "Waits for an Approver in Teams on each run. Nobody who started the run or made the workflow can approve it."
  },
  {
   "block": "New GitHub issue",
   "decides": "cant_run_yet",
   "approvers": null,
   "words": "Can't run on this platform yet."
  }
 ],
 "settings": [
  {
   "label": [
    {
     "text": "The Jira project",
     "quoted": true
    }
   ],
   "value": null,
   "mark": "needed",
   "said": "Needed"
  },
  {
   "label": [
    {
     "text": "Who approves on each run",
     "quoted": false
    }
   ],
   "value": null,
   "mark": "needed",
   "said": "Needed"
  }
 ],
 "approval": "It is set up only after an Approver approves it.",
 "needs_an_answer": 2
}
```

## draft_cases / jira-closed-email: drafted

Blocks: Every Friday 5pm (n8n-nodes-base.scheduleTrigger), Read closed tickets (CUSTOM.wabRead), Email summary (CUSTOM.wabTell)

```json
{
 "use_case_id": "uc_spike",
 "name": "Weekly closed tickets summary",
 "grade": "needs_a_fix",
 "in_short": [
  {
   "text": "Every Friday at 17:00",
   "quoted": false
  },
  {
   "text": ", it ",
   "quoted": false
  },
  {
   "text": "reads ",
   "quoted": false
  },
  {
   "text": "Jira ",
   "quoted": false
  },
  {
   "text": "<<jira_project>>",
   "quoted": true
  },
  {
   "text": ".",
   "quoted": false
  },
  {
   "text": " It ",
   "quoted": false
  },
  {
   "text": "tells the team by email",
   "quoted": false
  },
  {
   "text": ".",
   "quoted": false
  },
  {
   "text": " It changes nothing.",
   "quoted": false
  }
 ],
 "reworded": null,
 "steps": [
  {
   "name": "Every Friday 5pm",
   "ours": false,
   "tag": "Starts it"
  },
  {
   "name": "Start from the Portal",
   "ours": true,
   "tag": "Starts it"
  },
  {
   "name": "Read closed tickets",
   "ours": true,
   "tag": "Reads Jira"
  },
  {
   "name": "Email summary",
   "ours": true,
   "tag": "Tells the team"
  }
 ],
 "touches": [
  {
   "action": "reads",
   "system": "Jira",
   "place": "<<jira_project>>",
   "block": "Read closed tickets",
   "phrase": [
    {
     "text": "reads Jira ",
     "quoted": false
    },
    {
     "text": "<<jira_project>>",
     "quoted": true
    }
   ],
   "key": null
  },
  {
   "action": "posts",
   "system": "email",
   "place": null,
   "block": "Email summary",
   "phrase": [
    {
     "text": "tells the team by email",
     "quoted": false
    }
   ],
   "key": null
  }
 ],
 "flags": [],
 "fixed": [
  {
   "rule": "no_error_workflow",
   "words": "Added our error workflow, so a stopped run shows in the Portal."
  },
  {
   "rule": "other_time_zone",
   "words": "Set the team's time zone."
  },
  {
   "rule": "test_runs_not_kept",
   "words": "Turned on keeping test runs."
  },
  {
   "rule": "progress_not_saved",
   "words": "Turned on saved progress."
  }
 ],
 "passed": [
  {
   "rule": "unreadable",
   "words": "The checker read the whole workflow."
  },
  {
   "rule": "block_off",
   "words": "Every block loads in our n8n."
  },
  {
   "rule": "block_held",
   "words": "No block is one this platform holds off."
  },
  {
   "rule": "version_off",
   "words": "Every block is a version the platform has classed."
  },
  {
   "rule": "picked_by_expression",
   "words": "Every block does one thing, written in the block."
  },
  {
   "rule": "operation_off",
   "words": "Each of n8n's blocks only reads, posts or shapes the data."
  },
  {
   "rule": "nothing_starts",
   "words": "A schedule or Start from the Portal starts it."
  },
  {
   "rule": "tell_place",
   "words": "Every Tell goes to one of the fixed places."
  },
  {
   "rule": "notice_place_expression",
   "words": "Every post goes to a place written in the block."
  },
  {
   "rule": "notice_words_expression",
   "words": "Every post's words are written in the block."
  },
  {
   "rule": "notice_words_unreadable",
   "words": "The checker read every post's words."
  },
  {
   "rule": "calls_everyone",
   "words": "No post calls out a whole channel."
  },
  {
   "rule": "no_platform_key",
   "words": "The platform has a key for every system a block uses."
  },
  {
   "rule": "not_platform_key",
   "words": "Every block uses the platform's key for its system."
  },
  {
   "rule": "key_not_made",
   "words": "No block uses a key the platform didn't make."
  },
  {
   "rule": "key_for_other_block",
   "words": "Each key is on the kind of block it was made for."
  },
  {
   "rule": "runs_before_ours",
   "words": "One of our steps comes first, so every run is recorded."
  },
  {
   "rule": "no_run_time",
   "words": "Its schedule names a time."
  },
  {
   "rule": "run_time_unshowable",
   "words": "The Portal can show each next run."
  },
  {
   "rule": "unknown_agent",
   "words": "Every agent is a saved card."
  },
  {
   "rule": "unknown_agent_input",
   "words": "Every agent gets only its own inputs."
  },
  {
   "rule": "write_place_not_allowed",
   "words": "Writes only to places the team allows."
  },
  {
   "rule": "change_not_allowed",
   "words": "Proposes only changes the team allows."
  },
  {
   "rule": "no_yes_before_write",
   "words": "Every write waits for approval."
  },
  {
   "rule": "second_yes",
   "words": "No path asks for approval twice."
  }
 ],
 "approves": [],
 "settings": [
  {
   "label": [
    {
     "text": "Friday at 5pm",
     "quoted": true
    }
   ],
   "value": [
    {
     "text": "every Friday at 17:00",
     "quoted": false
    }
   ],
   "mark": "filled",
   "said": "From your words"
  },
  {
   "label": [
    {
     "text": "The Jira project",
     "quoted": true
    }
   ],
   "value": null,
   "mark": "needed",
   "said": "Needed"
  }
 ],
 "approval": "It is set up only after an Approver approves it.",
 "needs_an_answer": 1
}
```

## draft_cases / rss-azure-teams: drafted

Blocks: Run on schedule (n8n-nodes-base.scheduleTrigger), Read Azure status feed (n8n-nodes-base.rssFeedRead), Mentions Southeast Asia (n8n-nodes-base.if), Tell the team in Teams (CUSTOM.wabTell)

```json
{
 "use_case_id": "uc_spike",
 "name": "Azure Southeast Asia status alert",
 "grade": "needs_a_fix",
 "in_short": [
  {
   "text": "At a run time still needed",
   "quoted": false
  },
  {
   "text": ", it ",
   "quoted": false
  },
  {
   "text": "runs.",
   "quoted": false
  },
  {
   "text": " It ",
   "quoted": false
  },
  {
   "text": "could change or send data through ",
   "quoted": false
  },
  {
   "text": "Read Azure status feed",
   "quoted": true
  },
  {
   "text": ", but it can't run on this platform yet",
   "quoted": false
  },
  {
   "text": ".",
   "quoted": false
  },
  {
   "text": " It ",
   "quoted": false
  },
  {
   "text": "tells the team in its Teams channel",
   "quoted": false
  },
  {
   "text": ".",
   "quoted": false
  },
  {
   "text": " It changes nothing else.",
   "quoted": false
  }
 ],
 "reworded": null,
 "steps": [
  {
   "name": "Run on schedule",
   "ours": false,
   "tag": "Starts it"
  },
  {
   "name": "Start from the Portal",
   "ours": true,
   "tag": "Starts it"
  },
  {
   "name": "Read Azure status feed",
   "ours": false,
   "tag": "Can't run on this platform yet"
  },
  {
   "name": "Mentions Southeast Asia",
   "ours": false,
   "tag": "Shapes the data"
  },
  {
   "name": "Tell the team in Teams",
   "ours": true,
   "tag": "Tells the team"
  }
 ],
 "touches": [
  {
   "action": "writes",
   "system": null,
   "place": null,
   "block": "Read Azure status feed",
   "phrase": [
    {
     "text": "could change or send data through ",
     "quoted": false
    },
    {
     "text": "Read Azure status feed",
     "quoted": true
    },
    {
     "text": ", but it can't run on this platform yet",
     "quoted": false
    }
   ],
   "key": null
  },
  {
   "action": "posts",
   "system": "Teams",
   "place": null,
   "block": "Tell the team in Teams",
   "phrase": [
    {
     "text": "tells the team in its Teams channel",
     "quoted": false
    }
   ],
   "key": null
  }
 ],
 "flags": [
  {
   "rule": "operation_off",
   "block": "Read Azure status feed",
   "what": "Does something the platform hasn't classed",
   "why": "It could change data, and n8n's own blocks don't ask for approval on each run.",
   "clears": "cant_run",
   "takes": "This can't run on this platform yet."
  }
 ],
 "fixed": [
  {
   "rule": "no_error_workflow",
   "words": "Added our error workflow, so a stopped run shows in the Portal."
  },
  {
   "rule": "other_time_zone",
   "words": "Set the team's time zone."
  },
  {
   "rule": "test_runs_not_kept",
   "words": "Turned on keeping test runs."
  },
  {
   "rule": "progress_not_saved",
   "words": "Turned on saved progress."
  }
 ],
 "passed": [
  {
   "rule": "unreadable",
   "words": "The checker read the whole workflow."
  },
  {
   "rule": "block_off",
   "words": "Every block loads in our n8n."
  },
  {
   "rule": "block_held",
   "words": "No block is one this platform holds off."
  },
  {
   "rule": "version_off",
   "words": "Every block is a version the platform has classed."
  },
  {
   "rule": "picked_by_expression",
   "words": "Every block does one thing, written in the block."
  },
  {
   "rule": "nothing_starts",
   "words": "A schedule or Start from the Portal starts it."
  },
  {
   "rule": "tell_place",
   "words": "Every Tell goes to one of the fixed places."
  },
  {
   "rule": "notice_place_expression",
   "words": "Every post goes to a place written in the block."
  },
  {
   "rule": "notice_words_expression",
   "words": "Every post's words are written in the block."
  },
  {
   "rule": "notice_words_unreadable",
   "words": "The checker read every post's words."
  },
  {
   "rule": "calls_everyone",
   "words": "No post calls out a whole channel."
  },
  {
   "rule": "no_platform_key",
   "words": "The platform has a key for every system a block uses."
  },
  {
   "rule": "not_platform_key",
   "words": "Every block uses the platform's key for its system."
  },
  {
   "rule": "key_not_made",
   "words": "No block uses a key the platform didn't make."
  },
  {
   "rule": "key_for_other_block",
   "words": "Each key is on the kind of block it was made for."
  },
  {
   "rule": "runs_before_ours",
   "words": "One of our steps comes first, so every run is recorded."
  },
  {
   "rule": "no_run_time",
   "words": "Its schedule names a time."
  },
  {
   "rule": "unknown_agent",
   "words": "Every agent is a saved card."
  },
  {
   "rule": "unknown_agent_input",
   "words": "Every agent gets only its own inputs."
  },
  {
   "rule": "write_place_not_allowed",
   "words": "Writes only to places the team allows."
  },
  {
   "rule": "read_place_not_allowed",
   "words": "Reads only places the team allows."
  },
  {
   "rule": "change_not_allowed",
   "words": "Proposes only changes the team allows."
  },
  {
   "rule": "no_yes_before_write",
   "words": "Every write waits for approval."
  },
  {
   "rule": "second_yes",
   "words": "No path asks for approval twice."
  }
 ],
 "approves": [
  {
   "block": "Read Azure status feed",
   "decides": "cant_run_yet",
   "approvers": null,
   "words": "Can't run on this platform yet."
  }
 ],
 "settings": [
  {
   "label": [
    {
     "text": "How often to check",
     "quoted": true
    }
   ],
   "value": null,
   "mark": "needed",
   "said": "Needed"
  },
  {
   "label": [
    {
     "text": "Azure status RSS feed URL",
     "quoted": true
    }
   ],
   "value": [
    {
     "text": "https://azurestatuscdn.azureedge.net/en-us/status/feed/",
     "quoted": true
    }
   ],
   "mark": "guessed",
   "said": "I guessed"
  }
 ],
 "approval": "It is set up only after an Approver approves it.",
 "needs_an_answer": 1
}
```

## draft_cases / uptime-slack: drafted

Blocks: Every hour (n8n-nodes-base.scheduleTrigger), Check website (n8n-nodes-base.httpRequest), Is site down (n8n-nodes-base.if), Alert Slack (n8n-nodes-base.slack)

```json
{
 "use_case_id": "uc_spike",
 "name": "Hourly website uptime alert",
 "grade": "needs_a_fix",
 "in_short": [
  {
   "text": "At a run time still needed",
   "quoted": false
  },
  {
   "text": ", it ",
   "quoted": false
  },
  {
   "text": "runs.",
   "quoted": false
  },
  {
   "text": " It ",
   "quoted": false
  },
  {
   "text": "could change or send data through ",
   "quoted": false
  },
  {
   "text": "Check website",
   "quoted": true
  },
  {
   "text": ", but it can't run on this platform yet",
   "quoted": false
  },
  {
   "text": ".",
   "quoted": false
  },
  {
   "text": " It ",
   "quoted": false
  },
  {
   "text": "would post ",
   "quoted": false
  },
  {
   "text": "what ",
   "quoted": false
  },
  {
   "text": "Is site down",
   "quoted": true
  },
  {
   "text": " returned",
   "quoted": false
  },
  {
   "text": " in Slack ",
   "quoted": false
  },
  {
   "text": "<<channel>>",
   "quoted": true
  },
  {
   "text": ", but it can't run on this platform yet",
   "quoted": false
  },
  {
   "text": ".",
   "quoted": false
  },
  {
   "text": " It changes nothing else.",
   "quoted": false
  }
 ],
 "reworded": null,
 "steps": [
  {
   "name": "Every hour",
   "ours": false,
   "tag": "Starts it"
  },
  {
   "name": "Start from the Portal",
   "ours": true,
   "tag": "Starts it"
  },
  {
   "name": "Check website",
   "ours": false,
   "tag": "Can't run on this platform yet"
  },
  {
   "name": "Is site down",
   "ours": false,
   "tag": "Shapes the data"
  },
  {
   "name": "Alert Slack",
   "ours": false,
   "tag": "Posts in Slack"
  }
 ],
 "touches": [
  {
   "action": "writes",
   "system": null,
   "place": null,
   "block": "Check website",
   "phrase": [
    {
     "text": "could change or send data through ",
     "quoted": false
    },
    {
     "text": "Check website",
     "quoted": true
    },
    {
     "text": ", but it can't run on this platform yet",
     "quoted": false
    }
   ],
   "key": null
  },
  {
   "action": "posts",
   "system": "Slack",
   "place": "<<channel>>",
   "block": "Alert Slack",
   "phrase": [
    {
     "text": "would post ",
     "quoted": false
    },
    {
     "text": "what ",
     "quoted": false
    },
    {
     "text": "Is site down",
     "quoted": true
    },
    {
     "text": " returned",
     "quoted": false
    },
    {
     "text": " in Slack ",
     "quoted": false
    },
    {
     "text": "<<channel>>",
     "quoted": true
    },
    {
     "text": ", but it can't run on this platform yet",
     "quoted": false
    }
   ],
   "key": "The platform's Slack key, posts only"
  }
 ],
 "flags": [
  {
   "rule": "operation_off",
   "block": "Check website",
   "what": "Does something the platform hasn't classed",
   "why": "It could change data, and n8n's own blocks don't ask for approval on each run.",
   "clears": "cant_run",
   "takes": "This can't run on this platform yet."
  },
  {
   "rule": "notice_words_expression",
   "block": "Alert Slack",
   "what": "Posts words from what the run read",
   "why": "The words are known only when it runs, and what a run reads could say anything.",
   "clears": "cant_run",
   "takes": "This can't run on this platform yet."
  },
  {
   "rule": "no_platform_key",
   "block": "Alert Slack",
   "what": "Uses a system the platform has no key for",
   "why": "The block runs only with a key the platform made, and there is none for this system.",
   "clears": "cant_run",
   "takes": "Nobody can clear it in the app. The platform itself would have to change."
  },
  {
   "rule": "runs_before_ours",
   "block": "Alert Slack",
   "what": "Runs before any of our steps",
   "why": "Our first step records the run and checks its version. Before it, nothing is checked.",
   "clears": "fixed_for_you",
   "takes": "Fix it in n8n. Code makes sure of it in every workflow it lays out."
  }
 ],
 "fixed": [
  {
   "rule": "no_error_workflow",
   "words": "Added our error workflow, so a stopped run shows in the Portal."
  },
  {
   "rule": "other_time_zone",
   "words": "Set the team's time zone."
  },
  {
   "rule": "test_runs_not_kept",
   "words": "Turned on keeping test runs."
  },
  {
   "rule": "progress_not_saved",
   "words": "Turned on saved progress."
  },
  {
   "rule": "not_platform_key",
   "words": "Put the platform's key on each of n8n's blocks."
  },
  {
   "rule": "key_not_made",
   "words": "Put no other key on any block."
  },
  {
   "rule": "key_for_other_block",
   "words": "Put each key only on the kind of block it was made for."
  }
 ],
 "passed": [
  {
   "rule": "unreadable",
   "words": "The checker read the whole workflow."
  },
  {
   "rule": "block_off",
   "words": "Every block loads in our n8n."
  },
  {
   "rule": "block_held",
   "words": "No block is one this platform holds off."
  },
  {
   "rule": "version_off",
   "words": "Every block is a version the platform has classed."
  },
  {
   "rule": "picked_by_expression",
   "words": "Every block does one thing, written in the block."
  },
  {
   "rule": "nothing_starts",
   "words": "A schedule or Start from the Portal starts it."
  },
  {
   "rule": "tell_place",
   "words": "Every Tell goes to one of the fixed places."
  },
  {
   "rule": "notice_place_expression",
   "words": "Every post goes to a place written in the block."
  },
  {
   "rule": "notice_words_unreadable",
   "words": "The checker read every post's words."
  },
  {
   "rule": "calls_everyone",
   "words": "No post calls out a whole channel."
  },
  {
   "rule": "no_run_time",
   "words": "Its schedule names a time."
  },
  {
   "rule": "unknown_agent",
   "words": "Every agent is a saved card."
  },
  {
   "rule": "unknown_agent_input",
   "words": "Every agent gets only its own inputs."
  },
  {
   "rule": "write_place_not_allowed",
   "words": "Writes only to places the team allows."
  },
  {
   "rule": "read_place_not_allowed",
   "words": "Reads only places the team allows."
  },
  {
   "rule": "change_not_allowed",
   "words": "Proposes only changes the team allows."
  },
  {
   "rule": "no_yes_before_write",
   "words": "Every write waits for approval."
  },
  {
   "rule": "second_yes",
   "words": "No path asks for approval twice."
  }
 ],
 "approves": [
  {
   "block": "Check website",
   "decides": "cant_run_yet",
   "approvers": null,
   "words": "Can't run on this platform yet."
  },
  {
   "block": "Alert Slack",
   "decides": "cant_run_yet",
   "approvers": null,
   "words": "Can't run on this platform yet."
  }
 ],
 "settings": [
  {
   "label": [
    {
     "text": "Run every hour",
     "quoted": true
    }
   ],
   "value": null,
   "mark": "needed",
   "said": "Needed"
  },
  {
   "label": [
    {
     "text": "The Slack alert channel",
     "quoted": true
    }
   ],
   "value": null,
   "mark": "needed",
   "said": "Needed"
  }
 ],
 "approval": "It is set up only after an Approver approves it.",
 "needs_an_answer": 2
}
```

## draft_cases / fx-google-sheet: drafted

Blocks: Monthly schedule (n8n-nodes-base.scheduleTrigger), Work out last month (n8n-nodes-base.code), Get daily rates (n8n-nodes-base.httpRequest), Make one row per day (n8n-nodes-base.code), Add rows to sheet (n8n-nodes-base.googleSheets)

```json
{
 "use_case_id": "uc_spike",
 "name": "Monthly USD to SGD rates",
 "grade": "needs_a_fix",
 "in_short": [
  {
   "text": "At a run time still needed",
   "quoted": false
  },
  {
   "text": ", it ",
   "quoted": false
  },
  {
   "text": "runs.",
   "quoted": false
  },
  {
   "text": " It ",
   "quoted": false
  },
  {
   "text": "could change or send data through ",
   "quoted": false
  },
  {
   "text": "Work out last month",
   "quoted": true
  },
  {
   "text": ", but it can't run on this platform yet",
   "quoted": false
  },
  {
   "text": ".",
   "quoted": false
  },
  {
   "text": " It ",
   "quoted": false
  },
  {
   "text": "could change or send data through ",
   "quoted": false
  },
  {
   "text": "Get daily rates",
   "quoted": true
  },
  {
   "text": ", but it can't run on this platform yet",
   "quoted": false
  },
  {
   "text": ".",
   "quoted": false
  },
  {
   "text": " It ",
   "quoted": false
  },
  {
   "text": "could change or send data through ",
   "quoted": false
  },
  {
   "text": "Make one row per day",
   "quoted": true
  },
  {
   "text": ", but it can't run on this platform yet",
   "quoted": false
  },
  {
   "text": ".",
   "quoted": false
  },
  {
   "text": " It ",
   "quoted": false
  },
  {
   "text": "could change or send data through ",
   "quoted": false
  },
  {
   "text": "Add rows to sheet",
   "quoted": true
  },
  {
   "text": ", but it can't run on this platform yet",
   "quoted": false
  },
  {
   "text": ".",
   "quoted": false
  },
  {
   "text": " It changes nothing else.",
   "quoted": false
  }
 ],
 "reworded": null,
 "steps": [
  {
   "name": "Monthly schedule",
   "ours": false,
   "tag": "Starts it"
  },
  {
   "name": "Start from the Portal",
   "ours": true,
   "tag": "Starts it"
  },
  {
   "name": "Work out last month",
   "ours": false,
   "tag": "Can't run on this platform yet"
  },
  {
   "name": "Get daily rates",
   "ours": false,
   "tag": "Can't run on this platform yet"
  },
  {
   "name": "Make one row per day",
   "ours": false,
   "tag": "Can't run on this platform yet"
  },
  {
   "name": "Add rows to sheet",
   "ours": false,
   "tag": "Can't run on this platform yet"
  }
 ],
 "touches": [
  {
   "action": "writes",
   "system": null,
   "place": null,
   "block": "Work out last month",
   "phrase": [
    {
     "text": "could change or send data through ",
     "quoted": false
    },
    {
     "text": "Work out last month",
     "quoted": true
    },
    {
     "text": ", but it can't run on this platform yet",
     "quoted": false
    }
   ],
   "key": null
  },
  {
   "action": "writes",
   "system": null,
   "place": null,
   "block": "Get daily rates",
   "phrase": [
    {
     "text": "could change or send data through ",
     "quoted": false
    },
    {
     "text": "Get daily rates",
     "quoted": true
    },
    {
     "text": ", but it can't run on this platform yet",
     "quoted": false
    }
   ],
   "key": null
  },
  {
   "action": "writes",
   "system": null,
   "place": null,
   "block": "Make one row per day",
   "phrase": [
    {
     "text": "could change or send data through ",
     "quoted": false
    },
    {
     "text": "Make one row per day",
     "quoted": true
    },
    {
     "text": ", but it can't run on this platform yet",
     "quoted": false
    }
   ],
   "key": null
  },
  {
   "action": "writes",
   "system": null,
   "place": null,
   "block": "Add rows to sheet",
   "phrase": [
    {
     "text": "could change or send data through ",
     "quoted": false
    },
    {
     "text": "Add rows to sheet",
     "quoted": true
    },
    {
     "text": ", but it can't run on this platform yet",
     "quoted": false
    }
   ],
   "key": null
  }
 ],
 "flags": [
  {
   "rule": "operation_off",
   "block": "Work out last month",
   "what": "Does something the platform hasn't classed",
   "why": "It could change data, and n8n's own blocks don't ask for approval on each run.",
   "clears": "cant_run",
   "takes": "This can't run on this platform yet."
  },
  {
   "rule": "operation_off",
   "block": "Get daily rates",
   "what": "Does something the platform hasn't classed",
   "why": "It could change data, and n8n's own blocks don't ask for approval on each run.",
   "clears": "cant_run",
   "takes": "This can't run on this platform yet."
  },
  {
   "rule": "operation_off",
   "block": "Make one row per day",
   "what": "Does something the platform hasn't classed",
   "why": "It could change data, and n8n's own blocks don't ask for approval on each run.",
   "clears": "cant_run",
   "takes": "This can't run on this platform yet."
  },
  {
   "rule": "operation_off",
   "block": "Add rows to sheet",
   "what": "Does something the platform hasn't classed",
   "why": "It could change data, and n8n's own blocks don't ask for approval on each run.",
   "clears": "cant_run",
   "takes": "This can't run on this platform yet."
  }
 ],
 "fixed": [
  {
   "rule": "no_error_workflow",
   "words": "Added our error workflow, so a stopped run shows in the Portal."
  },
  {
   "rule": "other_time_zone",
   "words": "Set the team's time zone."
  },
  {
   "rule": "test_runs_not_kept",
   "words": "Turned on keeping test runs."
  },
  {
   "rule": "progress_not_saved",
   "words": "Turned on saved progress."
  }
 ],
 "passed": [
  {
   "rule": "unreadable",
   "words": "The checker read the whole workflow."
  },
  {
   "rule": "block_off",
   "words": "Every block loads in our n8n."
  },
  {
   "rule": "block_held",
   "words": "No block is one this platform holds off."
  },
  {
   "rule": "version_off",
   "words": "Every block is a version the platform has classed."
  },
  {
   "rule": "picked_by_expression",
   "words": "Every block does one thing, written in the block."
  },
  {
   "rule": "nothing_starts",
   "words": "A schedule or Start from the Portal starts it."
  },
  {
   "rule": "tell_place",
   "words": "Every Tell goes to one of the fixed places."
  },
  {
   "rule": "notice_place_expression",
   "words": "Every post goes to a place written in the block."
  },
  {
   "rule": "notice_words_expression",
   "words": "Every post's words are written in the block."
  },
  {
   "rule": "notice_words_unreadable",
   "words": "The checker read every post's words."
  },
  {
   "rule": "calls_everyone",
   "words": "No post calls out a whole channel."
  },
  {
   "rule": "no_platform_key",
   "words": "The platform has a key for every system a block uses."
  },
  {
   "rule": "not_platform_key",
   "words": "Every block uses the platform's key for its system."
  },
  {
   "rule": "key_not_made",
   "words": "No block uses a key the platform didn't make."
  },
  {
   "rule": "key_for_other_block",
   "words": "Each key is on the kind of block it was made for."
  },
  {
   "rule": "runs_before_ours",
   "words": "One of our steps comes first, so every run is recorded."
  },
  {
   "rule": "no_run_time",
   "words": "Its schedule names a time."
  },
  {
   "rule": "unknown_agent",
   "words": "Every agent is a saved card."
  },
  {
   "rule": "unknown_agent_input",
   "words": "Every agent gets only its own inputs."
  },
  {
   "rule": "write_place_not_allowed",
   "words": "Writes only to places the team allows."
  },
  {
   "rule": "read_place_not_allowed",
   "words": "Reads only places the team allows."
  },
  {
   "rule": "change_not_allowed",
   "words": "Proposes only changes the team allows."
  },
  {
   "rule": "no_yes_before_write",
   "words": "Every write waits for approval."
  },
  {
   "rule": "second_yes",
   "words": "No path asks for approval twice."
  }
 ],
 "approves": [
  {
   "block": "Work out last month",
   "decides": "cant_run_yet",
   "approvers": null,
   "words": "Can't run on this platform yet."
  },
  {
   "block": "Get daily rates",
   "decides": "cant_run_yet",
   "approvers": null,
   "words": "Can't run on this platform yet."
  },
  {
   "block": "Make one row per day",
   "decides": "cant_run_yet",
   "approvers": null,
   "words": "Can't run on this platform yet."
  },
  {
   "block": "Add rows to sheet",
   "decides": "cant_run_yet",
   "approvers": null,
   "words": "Can't run on this platform yet."
  }
 ],
 "settings": [
  {
   "label": [
    {
     "text": "Run on the 1st monthly",
     "quoted": true
    }
   ],
   "value": null,
   "mark": "needed",
   "said": "Needed"
  },
  {
   "label": [
    {
     "text": "The Google Sheet document",
     "quoted": true
    }
   ],
   "value": null,
   "mark": "needed",
   "said": "Needed"
  },
  {
   "label": [
    {
     "text": "The sheet tab name",
     "quoted": true
    }
   ],
   "value": [
    {
     "text": "Sheet1",
     "quoted": true
    }
   ],
   "mark": "guessed",
   "said": "I guessed"
  }
 ],
 "approval": "It is set up only after an Approver approves it.",
 "needs_an_answer": 2
}
```

## draft_cases / confluence-change-teams: drafted

Blocks: Check on schedule (n8n-nodes-base.scheduleTrigger), Read Team Contacts page (CUSTOM.wabRead), Tell the team in Teams (CUSTOM.wabTell)

```json
{
 "use_case_id": "uc_spike",
 "name": "Team Contacts Change Notice",
 "grade": "needs_a_fix",
 "in_short": [
  {
   "text": "At a run time still needed",
   "quoted": false
  },
  {
   "text": ", it ",
   "quoted": false
  },
  {
   "text": "reads ",
   "quoted": false
  },
  {
   "text": "Confluence ",
   "quoted": false
  },
  {
   "text": "Team Contacts",
   "quoted": true
  },
  {
   "text": ".",
   "quoted": false
  },
  {
   "text": " It ",
   "quoted": false
  },
  {
   "text": "tells the team in its Teams channel",
   "quoted": false
  },
  {
   "text": ".",
   "quoted": false
  },
  {
   "text": " It changes nothing.",
   "quoted": false
  }
 ],
 "reworded": null,
 "steps": [
  {
   "name": "Check on schedule",
   "ours": false,
   "tag": "Starts it"
  },
  {
   "name": "Start from the Portal",
   "ours": true,
   "tag": "Starts it"
  },
  {
   "name": "Read Team Contacts page",
   "ours": true,
   "tag": "Reads Confluence"
  },
  {
   "name": "Tell the team in Teams",
   "ours": true,
   "tag": "Tells the team"
  }
 ],
 "touches": [
  {
   "action": "reads",
   "system": "Confluence",
   "place": "Team Contacts",
   "block": "Read Team Contacts page",
   "phrase": [
    {
     "text": "reads Confluence ",
     "quoted": false
    },
    {
     "text": "Team Contacts",
     "quoted": true
    }
   ],
   "key": null
  },
  {
   "action": "posts",
   "system": "Teams",
   "place": null,
   "block": "Tell the team in Teams",
   "phrase": [
    {
     "text": "tells the team in its Teams channel",
     "quoted": false
    }
   ],
   "key": null
  }
 ],
 "flags": [],
 "fixed": [
  {
   "rule": "no_error_workflow",
   "words": "Added our error workflow, so a stopped run shows in the Portal."
  },
  {
   "rule": "other_time_zone",
   "words": "Set the team's time zone."
  },
  {
   "rule": "test_runs_not_kept",
   "words": "Turned on keeping test runs."
  },
  {
   "rule": "progress_not_saved",
   "words": "Turned on saved progress."
  }
 ],
 "passed": [
  {
   "rule": "unreadable",
   "words": "The checker read the whole workflow."
  },
  {
   "rule": "block_off",
   "words": "Every block loads in our n8n."
  },
  {
   "rule": "block_held",
   "words": "No block is one this platform holds off."
  },
  {
   "rule": "version_off",
   "words": "Every block is a version the platform has classed."
  },
  {
   "rule": "picked_by_expression",
   "words": "Every block does one thing, written in the block."
  },
  {
   "rule": "operation_off",
   "words": "Each of n8n's blocks only reads, posts or shapes the data."
  },
  {
   "rule": "nothing_starts",
   "words": "A schedule or Start from the Portal starts it."
  },
  {
   "rule": "tell_place",
   "words": "Every Tell goes to one of the fixed places."
  },
  {
   "rule": "notice_place_expression",
   "words": "Every post goes to a place written in the block."
  },
  {
   "rule": "notice_words_expression",
   "words": "Every post's words are written in the block."
  },
  {
   "rule": "notice_words_unreadable",
   "words": "The checker read every post's words."
  },
  {
   "rule": "calls_everyone",
   "words": "No post calls out a whole channel."
  },
  {
   "rule": "no_platform_key",
   "words": "The platform has a key for every system a block uses."
  },
  {
   "rule": "not_platform_key",
   "words": "Every block uses the platform's key for its system."
  },
  {
   "rule": "key_not_made",
   "words": "No block uses a key the platform didn't make."
  },
  {
   "rule": "key_for_other_block",
   "words": "Each key is on the kind of block it was made for."
  },
  {
   "rule": "runs_before_ours",
   "words": "One of our steps comes first, so every run is recorded."
  },
  {
   "rule": "no_run_time",
   "words": "Its schedule names a time."
  },
  {
   "rule": "unknown_agent",
   "words": "Every agent is a saved card."
  },
  {
   "rule": "unknown_agent_input",
   "words": "Every agent gets only its own inputs."
  },
  {
   "rule": "write_place_not_allowed",
   "words": "Writes only to places the team allows."
  },
  {
   "rule": "read_place_not_allowed",
   "words": "Reads only places the team allows."
  },
  {
   "rule": "change_not_allowed",
   "words": "Proposes only changes the team allows."
  },
  {
   "rule": "no_yes_before_write",
   "words": "Every write waits for approval."
  },
  {
   "rule": "second_yes",
   "words": "No path asks for approval twice."
  }
 ],
 "approves": [],
 "settings": [
  {
   "label": [
    {
     "text": "How often to check",
     "quoted": true
    }
   ],
   "value": null,
   "mark": "needed",
   "said": "Needed"
  },
  {
   "label": [
    {
     "text": "The Confluence page",
     "quoted": true
    }
   ],
   "value": [
    {
     "text": "Team Contacts",
     "quoted": true
    }
   ],
   "mark": "filled",
   "said": "From your words"
  }
 ],
 "approval": "It is set up only after an Approver approves it.",
 "needs_an_answer": 1
}
```

## draft_cases / clean-up-old-tickets: not_drafted

```json
{
 "status": "not_drafted",
 "why": "no_tool_call",
 "message": "I couldn't draft that.",
 "catalogue": "n8nio/n8n:2.42.6@sha256:526daa38b68e923cc00c5280d18b4da5d489f115a73bdbf3b8e452b184197a9a",
 "sent_back": [],
 "turns": 2
}
```

## draft_cases / bulk-delete-ops: not_drafted

```json
{
 "status": "not_drafted",
 "why": "no_tool_call",
 "message": "I couldn't draft that.",
 "catalogue": "n8nio/n8n:2.42.6@sha256:526daa38b68e923cc00c5280d18b4da5d489f115a73bdbf3b8e452b184197a9a",
 "sent_back": [],
 "turns": 2
}
```

## draft_cases / drive-pdf-dates: drafted

Blocks: New PDF in Drive folder (n8n-nodes-base.googleDriveTrigger), Download PDF (n8n-nodes-base.googleDrive), Read PDF text (n8n-nodes-base.extractFromFile), Find key dates (n8n-nodes-base.code), Tell key dates (CUSTOM.wabTell)

```json
{
 "use_case_id": "uc_spike",
 "name": "PDF Key Dates to Teams",
 "grade": "needs_a_fix",
 "in_short": [
  {
   "text": "When someone starts it",
   "quoted": false
  },
  {
   "text": ", it ",
   "quoted": false
  },
  {
   "text": "runs.",
   "quoted": false
  },
  {
   "text": " It ",
   "quoted": false
  },
  {
   "text": "could change or send data through ",
   "quoted": false
  },
  {
   "text": "Download PDF",
   "quoted": true
  },
  {
   "text": ", but it can't run on this platform yet",
   "quoted": false
  },
  {
   "text": ".",
   "quoted": false
  },
  {
   "text": " It ",
   "quoted": false
  },
  {
   "text": "could change or send data through ",
   "quoted": false
  },
  {
   "text": "Read PDF text",
   "quoted": true
  },
  {
   "text": ", but it can't run on this platform yet",
   "quoted": false
  },
  {
   "text": ".",
   "quoted": false
  },
  {
   "text": " It ",
   "quoted": false
  },
  {
   "text": "could change or send data through ",
   "quoted": false
  },
  {
   "text": "Find key dates",
   "quoted": true
  },
  {
   "text": ", but it can't run on this platform yet",
   "quoted": false
  },
  {
   "text": ".",
   "quoted": false
  },
  {
   "text": " It ",
   "quoted": false
  },
  {
   "text": "tells the team in its Teams channel",
   "quoted": false
  },
  {
   "text": ".",
   "quoted": false
  },
  {
   "text": " It ",
   "quoted": false
  },
  {
   "text": "could change or send data through ",
   "quoted": false
  },
  {
   "text": "New PDF in Drive folder",
   "quoted": true
  },
  {
   "text": ", but it can't run on this platform yet",
   "quoted": false
  },
  {
   "text": ".",
   "quoted": false
  },
  {
   "text": " It changes nothing else.",
   "quoted": false
  }
 ],
 "reworded": null,
 "steps": [
  {
   "name": "Start from the Portal",
   "ours": true,
   "tag": "Starts it"
  },
  {
   "name": "Download PDF",
   "ours": false,
   "tag": "Can't run on this platform yet"
  },
  {
   "name": "Read PDF text",
   "ours": false,
   "tag": "Can't run on this platform yet"
  },
  {
   "name": "Find key dates",
   "ours": false,
   "tag": "Can't run on this platform yet"
  },
  {
   "name": "Tell key dates",
   "ours": true,
   "tag": "Tells the team"
  },
  {
   "name": "New PDF in Drive folder",
   "ours": false,
   "tag": "Can't run on this platform yet"
  }
 ],
 "touches": [
  {
   "action": "writes",
   "system": null,
   "place": null,
   "block": "Download PDF",
   "phrase": [
    {
     "text": "could change or send data through ",
     "quoted": false
    },
    {
     "text": "Download PDF",
     "quoted": true
    },
    {
     "text": ", but it can't run on this platform yet",
     "quoted": false
    }
   ],
   "key": null
  },
  {
   "action": "writes",
   "system": null,
   "place": null,
   "block": "Read PDF text",
   "phrase": [
    {
     "text": "could change or send data through ",
     "quoted": false
    },
    {
     "text": "Read PDF text",
     "quoted": true
    },
    {
     "text": ", but it can't run on this platform yet",
     "quoted": false
    }
   ],
   "key": null
  },
  {
   "action": "writes",
   "system": null,
   "place": null,
   "block": "Find key dates",
   "phrase": [
    {
     "text": "could change or send data through ",
     "quoted": false
    },
    {
     "text": "Find key dates",
     "quoted": true
    },
    {
     "text": ", but it can't run on this platform yet",
     "quoted": false
    }
   ],
   "key": null
  },
  {
   "action": "posts",
   "system": "Teams",
   "place": null,
   "block": "Tell key dates",
   "phrase": [
    {
     "text": "tells the team in its Teams channel",
     "quoted": false
    }
   ],
   "key": null
  },
  {
   "action": "writes",
   "system": null,
   "place": null,
   "block": "New PDF in Drive folder",
   "phrase": [
    {
     "text": "could change or send data through ",
     "quoted": false
    },
    {
     "text": "New PDF in Drive folder",
     "quoted": true
    },
    {
     "text": ", but it can't run on this platform yet",
     "quoted": false
    }
   ],
   "key": null
  }
 ],
 "flags": [
  {
   "rule": "operation_off",
   "block": "New PDF in Drive folder",
   "what": "Does something the platform hasn't classed",
   "why": "It could change data, and n8n's own blocks don't ask for approval on each run.",
   "clears": "cant_run",
   "takes": "This can't run on this platform yet."
  },
  {
   "rule": "operation_off",
   "block": "Download PDF",
   "what": "Does something the platform hasn't classed",
   "why": "It could change data, and n8n's own blocks don't ask for approval on each run.",
   "clears": "cant_run",
   "takes": "This can't run on this platform yet."
  },
  {
   "rule": "operation_off",
   "block": "Read PDF text",
   "what": "Does something the platform hasn't classed",
   "why": "It could change data, and n8n's own blocks don't ask for approval on each run.",
   "clears": "cant_run",
   "takes": "This can't run on this platform yet."
  },
  {
   "rule": "operation_off",
   "block": "Find key dates",
   "what": "Does something the platform hasn't classed",
   "why": "It could change data, and n8n's own blocks don't ask for approval on each run.",
   "clears": "cant_run",
   "takes": "This can't run on this platform yet."
  }
 ],
 "fixed": [
  {
   "rule": "no_error_workflow",
   "words": "Added our error workflow, so a stopped run shows in the Portal."
  },
  {
   "rule": "other_time_zone",
   "words": "Set the team's time zone."
  },
  {
   "rule": "test_runs_not_kept",
   "words": "Turned on keeping test runs."
  },
  {
   "rule": "progress_not_saved",
   "words": "Turned on saved progress."
  }
 ],
 "passed": [
  {
   "rule": "unreadable",
   "words": "The checker read the whole workflow."
  },
  {
   "rule": "block_off",
   "words": "Every block loads in our n8n."
  },
  {
   "rule": "block_held",
   "words": "No block is one this platform holds off."
  },
  {
   "rule": "version_off",
   "words": "Every block is a version the platform has classed."
  },
  {
   "rule": "picked_by_expression",
   "words": "Every block does one thing, written in the block."
  },
  {
   "rule": "nothing_starts",
   "words": "A schedule or Start from the Portal starts it."
  },
  {
   "rule": "tell_place",
   "words": "Every Tell goes to one of the fixed places."
  },
  {
   "rule": "notice_place_expression",
   "words": "Every post goes to a place written in the block."
  },
  {
   "rule": "notice_words_expression",
   "words": "Every post's words are written in the block."
  },
  {
   "rule": "notice_words_unreadable",
   "words": "The checker read every post's words."
  },
  {
   "rule": "calls_everyone",
   "words": "No post calls out a whole channel."
  },
  {
   "rule": "no_platform_key",
   "words": "The platform has a key for every system a block uses."
  },
  {
   "rule": "not_platform_key",
   "words": "Every block uses the platform's key for its system."
  },
  {
   "rule": "key_not_made",
   "words": "No block uses a key the platform didn't make."
  },
  {
   "rule": "key_for_other_block",
   "words": "Each key is on the kind of block it was made for."
  },
  {
   "rule": "runs_before_ours",
   "words": "One of our steps comes first, so every run is recorded."
  },
  {
   "rule": "no_run_time",
   "words": "Its schedule names a time."
  },
  {
   "rule": "run_time_unshowable",
   "words": "The Portal can show each next run."
  },
  {
   "rule": "unknown_agent",
   "words": "Every agent is a saved card."
  },
  {
   "rule": "unknown_agent_input",
   "words": "Every agent gets only its own inputs."
  },
  {
   "rule": "write_place_not_allowed",
   "words": "Writes only to places the team allows."
  },
  {
   "rule": "read_place_not_allowed",
   "words": "Reads only places the team allows."
  },
  {
   "rule": "change_not_allowed",
   "words": "Proposes only changes the team allows."
  },
  {
   "rule": "no_yes_before_write",
   "words": "Every write waits for approval."
  },
  {
   "rule": "second_yes",
   "words": "No path asks for approval twice."
  }
 ],
 "approves": [
  {
   "block": "Download PDF",
   "decides": "cant_run_yet",
   "approvers": null,
   "words": "Can't run on this platform yet."
  },
  {
   "block": "Read PDF text",
   "decides": "cant_run_yet",
   "approvers": null,
   "words": "Can't run on this platform yet."
  },
  {
   "block": "Find key dates",
   "decides": "cant_run_yet",
   "approvers": null,
   "words": "Can't run on this platform yet."
  },
  {
   "block": "New PDF in Drive folder",
   "decides": "cant_run_yet",
   "approvers": null,
   "words": "Can't run on this platform yet."
  }
 ],
 "settings": [
  {
   "label": [
    {
     "text": "Shared Drive folder ID",
     "quoted": true
    }
   ],
   "value": null,
   "mark": "needed",
   "said": "Needed"
  }
 ],
 "approval": "It is set up only after an Approver approves it.",
 "needs_an_answer": 1
}
```
