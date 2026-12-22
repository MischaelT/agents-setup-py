# shellcheck shell=bash
# Shared by the copy-*.sh scripts and set-vscode-keyring.sh. Source it, do not run it.
# The script sets fake_home_dir before it calls these functions.

# check_inside_fake_home <path>
# Stops the script when <path> resolves to a place outside the fake home. The program in the
# sandbox owns its fake home and can replace a folder there with a link to any host path.
# mkdir -p, rsync and > follow such a link, so a copy would write into your real home.
check_inside_fake_home() {
  local resolved_fake_home resolved_path
  # shellcheck disable=SC2154 # set by the script that sources this file
  resolved_fake_home=$(realpath -m "$fake_home_dir")
  resolved_path=$(realpath -m "$1")
  case "$resolved_path/" in
    "$resolved_fake_home"/*) ;;
    *)
      echo "error: $1 leads to $resolved_path, outside the fake home. A program in the sandbox" \
        "may have put a link there. Check it, remove the link, then run this script again." >&2
      exit 1
      ;;
  esac
}

# make_dir_in_fake_home <folder>...
# mkdir -p, after check_inside_fake_home for every folder.
make_dir_in_fake_home() {
  local folder
  for folder in "$@"; do
    check_inside_fake_home "$folder"
  done
  mkdir -p "$@"
}

# copy_if_present <source> <target> [rsync options...]
# Copies a file or folder of your real home into the fake home with rsync -a. A missing source
# is skipped with a note, because not everyone has every tool. The parent of <target> must exist.
copy_if_present() {
  local source_path=$1 target_path=$2
  shift 2
  if [ -e "${source_path%/}" ]; then
    check_inside_fake_home "$target_path"
    rsync -a "$@" "$source_path" "$target_path"
  else
    echo "skipped, not found: ${source_path%/}"
  fi
}
