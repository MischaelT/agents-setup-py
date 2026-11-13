# shellcheck shell=bash
# Shared by the copy-*.sh scripts. Source it, do not run it.

# copy_if_present <source> <target> [rsync options...]
# Copies a file or folder of your real home into the fake home with rsync -a. A missing source
# is skipped with a note, because not everyone has every tool. The parent of <target> must exist.
copy_if_present() {
  local source_path=$1 target_path=$2
  shift 2
  if [ -e "${source_path%/}" ]; then
    rsync -a "$@" "$source_path" "$target_path"
  else
    echo "skipped, not found: ${source_path%/}"
  fi
}
