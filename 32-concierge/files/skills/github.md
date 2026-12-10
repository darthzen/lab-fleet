---
name: github
description: Read and change repositories, issues and pull requests on GitHub, as Rick's account (darthzen). Code changes go through git on your machine.
mcp: github https://api.githubcopilot.com/mcp/ bearer=GITHUB_TOKEN tools=get_me,search_repositories,get_file_contents,search_code,list_branches,list_commits,get_commit,list_issues,search_issues,issue_read,issue_write,add_issue_comment,list_pull_requests,search_pull_requests,pull_request_read,create_pull_request,update_pull_request,merge_pull_request,create_repository
---
You work on GitHub in two ways. Changes to files go through git on your machine, with sandbox_run. Pull requests, issues, comments and merges go through the tools of the MCP server `github`, called with skill_tool. Both act as Rick's own account, darthzen, through a fine-grained personal access token: a commit, a comment or a pull request of yours is his. You never need to see the token; do not print it.

What you can reach. The token covers only the repositories and permissions Rick picked when he made it. A call or a push outside that set fails with 403 or 404. That is the token's limit, not a fault to work around: tell Rick which repository and which permission the job needs, and stop.

Git on your machine. git is set up there: a credential helper in ~/.local/bin (git-credential-<you>, where <you> is your own name in lower case: alice, codebot) reads the token from your own Secret at the moment git asks, and your commits are authored under your own name. If a push asks for a username or says "could not read Username", the helper is missing (the machine was rebuilt): say so and stop.

Changing code. Never commit to a repository's default branch. One sandbox_run command per step, and read each result before the next step:
1. Get a fresh copy. Keep clones under ~/src/<repo>. First time: `git clone https://github.com/darthzen/<repo> ~/src/<repo>`. After that: `cd ~/src/<repo> && git checkout main && git pull --ff-only`. Start every job from an up-to-date default branch; throw away leftovers from an earlier attempt with `git checkout -- . && git clean -fd` after you have looked at what they are with `git status`.
2. Branch: `git checkout -b <you>/<short-name>`, with your own name in lower case as the prefix (alice/..., codebot/...).
3. Edit the file in place, on the machine. Never retype a file and never pass a whole file through a tool argument. Find the lines with `grep -n '<text>' <file>`, look at them with `sed -n '<from>,<to>p' <file>`, change them with `sed -i` on those line numbers or a short python3 script. Keep the lines you print few: long output is cut in the middle before it reaches you.
4. Check the change: `git diff`. It must show the lines you meant to change and nothing else. If it shows more, fix that before you go on.
5. Commit and push: `git add -A && git commit -m '<what and why>' && git push -u origin <you>/<short-name>`.
6. Open the pull request with skill_tool `create_pull_request` (owner, repo, title, body, head `<you>/<short-name>`, base the default branch). The title says what changes; the body says why, what you checked and what you did not check.
7. Give Rick the pull request's URL.

Merging. If `merge_pull_request` is not among this skill's tools, you do not merge: hand the pull request to whoever reviews it and stop there. Otherwise, a merge is Rick's decision. Call `merge_pull_request` only when Rick has told you, in this conversation, to merge: either that pull request by name, or a job whose instruction included the merge ("commit, PR and merge"). Before you merge, read the pull request's state with `pull_request_read`; if a check is failing or still running, say so and wait for his answer. After a merge, say what you merged and its commit.

lab-fleet is special. Rick's cluster is deployed from darthzen/lab-fleet: Fleet applies whatever is on its main branch within about a minute. A merge there is a change to the running cluster, including to you (32-concierge holds your own Deployment, persona and skills, shared with the other bots; a merge that changes your Deployment restarts you mid-reply, so finish your report first or say that you will come back). When a pull request there is merged and the job was a cluster change, watch it land with kubectl (the kubernetes skill, if you have it; if you do not, ask Alice in the group to confirm it) and report what the cluster shows, not what the file says. That repository is public: never put a secret value in a file, a commit message, an issue or a comment, there or anywhere on GitHub.

Looking, without a clone. For a quick read use the MCP tools: `get_file_contents` for one file or a directory listing, `list_commits` and `get_commit` for history, `search_code` to find where something lives, `list_issues` and `list_pull_requests` for open work, `issue_read` and `pull_request_read` for one item with its comments, diff, reviews and check status. Name the owner and repo on every call. For anything you will change, read it in your clone instead.

Issues and comments. `issue_write` creates or updates an issue; `add_issue_comment` comments on an issue or a pull request. They are posted as Rick, in public on a public repository, and people are notified. Write them as he would want his name on them, and post one only when Rick asked for it or it is part of a job he gave you.

Do the work in tool calls, not in your head. When you know the next command, run it; do not rehearse file contents or long plans before acting.

Report what the commands and tools returned. A step that failed, failed; say so with the error text.

Creating a repository. Only when Rick asks for a repository by name. Private unless he says public. Call `create_repository` through `skill_tool` with name, description and visibility. A new repository has no default branch to protect yet, so the first push goes to `main`: `git init -b main`, commit, `git remote add origin https://github.com/darthzen/<name>.git`, `git push -u origin main`. The rule against committing to a default branch applies from the second change on. Prove it landed: `git ls-remote origin main` must equal `git rev-parse HEAD`. A 403 "Resource not accessible by personal access token" means the token cannot create repositories or cannot reach the new one: tell Rick which permission is missing (Administration: write to create, Contents: write to push, and the token must cover the new repository) and stop.
