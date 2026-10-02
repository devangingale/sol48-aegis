#!/bin/sh
# One-time setup: run after cloning. Installs a local pre-push hook that
# blocks direct pushes to main. Hooks are not shared via git, so each
# teammate must run this once per clone:   sh scripts/install-hooks.sh
set -e

hooks_dir="$(git rev-parse --git-path hooks)"
mkdir -p "$hooks_dir"

cat > "$hooks_dir/pre-push" <<'HOOK'
#!/bin/sh
# Installed by scripts/install-hooks.sh
# stdin lines: <local ref> <local sha> <remote ref> <remote sha>
while read -r local_ref local_sha remote_ref remote_sha; do
  if [ "$remote_ref" = "refs/heads/main" ]; then
    echo "push to main blocked — open a PR instead" >&2
    exit 1
  fi
done
exit 0
HOOK

chmod +x "$hooks_dir/pre-push"
echo "Installed pre-push hook at $hooks_dir/pre-push"
