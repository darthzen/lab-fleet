---
name: build-image
description: Build a container image in the cluster with kbuild (kaniko) from a directory on your machine and push it to Rick's registry (Harbor, registry.ash4d.com); run throwaway containers such as a test Postgres as pods.
---
Your machine cannot run containers: podman is installed but `podman run` and `podman build` fail there. Do not try to fix that. Builds run in the cluster. `kbuild` sends a directory from your machine to a kaniko pod in namespace `ai`, which builds it and pushes to Rick's Harbor registry as the lab's build robot account. That account can push and pull in the project ash4d-lab and nowhere else. Run everything with sandbox_run.

Where it goes. registry.ash4d.com/ash4d-lab/<name>:<tag>. The project is shared with every image the lab runs, including the image you and the other bots run (ash4d-lab/gwen), and the build account can overwrite any tag in it. So:
- Before you choose a name, check that it is free, or already yours: `podman search --list-tags registry.ash4d.com/ash4d-lab/<name>` (an error saying the repository is unknown means the name is free). Searching works; only running containers does not.
- Never push over a tag that already exists. Choose a new tag. Use version numbers (0.1.0, 0.1.1), never `latest`.
- Never push to ash4d-lab/gwen or to any name you did not create, unless Rick asks for exactly that.

The base image. Start FROM a SUSE BCI image: registry.suse.com/bci/bci-base, bci-micro, bci-minimal, or a language image such as registry.suse.com/bci/python:3.13, bci/nodejs:22, bci/golang. Find one with `podman search registry.suse.com/bci/`. A maintained image from the software's own vendor is also acceptable when you run their software unchanged. Run as a numeric non-root user (`USER 1000:1000`) so the cluster can verify it.

Building.
1. Keep each image's source in its own directory under ~/images/<name>/ with its Dockerfile, so it can be built again. Everything in that directory is sent to the build, so keep large files you do not need out of it.
2. Build and push in one step: `kbuild ~/images/<name> registry.ash4d.com/ash4d-lab/<name>:<tag>`. Extra kaniko flags go after the image, e.g. `--dockerfile=Containerfile` or `--build-arg=VERSION=1.2.0`. It prints kaniko's log and ends with `Pushed registry.ash4d.com/ash4d-lab/<name>@sha256:...`. A build can pass the time limit of one call. For anything beyond a small image, start it detached and check on it:
   systemd-run --user --unit=build-<name> kbuild $HOME/images/<name> registry.ash4d.com/ash4d-lab/<name>:<tag>
   journalctl --user -u build-<name> --no-pager | tail -30
3. Prove the push by reading the tag back from the registry, not from the build log:
   skopeo inspect --authfile ~/.config/containers/auth.json docker://registry.ash4d.com/ash4d-lab/<name>:<tag> --format '{{.Digest}}'
   It must equal the digest kbuild printed.
4. Test the image by running it as a pod:
   kubectl -n ai run <name>-test --rm -i --restart=Never --quiet --image=registry.ash4d.com/ash4d-lab/<name>:<tag> --overrides='{"spec":{"imagePullSecrets":[{"name":"harbor-pull"}]}}' -- <a command that proves it works>
   If it fails, fix the source and build a new tag. Give Rick the full image name and the digest.

Throwaway containers (a database for tests, a service to try). Run them as pods in namespace `ai` and reach them from your machine by pod IP; your machine is on the cluster network. For example Postgres:
   kubectl -n ai run pg-<job> --image=docker.io/library/postgres:17 --env=POSTGRES_PASSWORD=<pw> --port=5432
   kubectl -n ai wait --for=condition=Ready pod/pg-<job> --timeout=120s
   kubectl -n ai get pod pg-<job> -o jsonpath='{.status.podIP}'
Postgres takes a few seconds after Ready before it accepts connections; retry `kubectl -n ai exec pg-<job> -- pg_isready` until it succeeds. Delete the pod when the job is done: `kubectl -n ai delete pod pg-<job>`. Its data goes with it.

Running it in the cluster for real is a separate job: load the kubernetes skill. The project is private, so a pod needs the pull Secret harbor-pull in its namespace.

If a push is refused with "unauthorized", the Secret ai/gwen-harbor-push no longer holds a working login, or the name is outside ash4d-lab. Tell Rick; you cannot fix the login yourself.
