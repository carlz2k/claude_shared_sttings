# Source from ~/.zshrc. Routes `claude` through the Headroom proxy when it is installed.
claude() {
  if command -v headroom >/dev/null 2>&1; then
    headroom wrap claude "$@"
  else
    command claude "$@"
  fi
}
export HEADROOM_MODE=token
# Never lossy-compress Read results. Read only at proxy startup: after changing it, restart the proxy
# (scripts/restart-headroom-proxy.sh), or the running proxy keeps the old value.
export HEADROOM_PROTECT_TOOL_RESULTS=Read
# Output shaping: verbosity steering (default level 2) + effort routing; 10% holdout gives a measured saving.
export HEADROOM_OUTPUT_SHAPER=1
export HEADROOM_OUTPUT_HOLDOUT=0.1
