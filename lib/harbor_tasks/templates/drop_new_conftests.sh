# pytest loads every conftest.py on the path to the tests, so a conftest.py that the submission adds can change
# test outcomes. Before the test patch is applied, delete each conftest.py in the repo that the base commit does not
# have, and any conftest.py above the repo. A conftest.py the base commit has is kept, because some images edit one
# at build time, and so is one inside a submodule of the base commit. git replace refs are ignored, and the reward
# stays 0 if the base commit is missing or the files can't all be checked and deleted.
drop_new_conftests() (
  set -o pipefail
  export GIT_NO_REPLACE_OBJECTS=1 GIT_LITERAL_PATHSPECS=1
  base=@@BASE_COMMIT@@
  [ "$(git cat-file -t "$base" 2>/dev/null)" = commit ] || exit 1
  # Returns 0 if the base commit has $1, or a submodule that holds it, and 1 if not. Exits on a git error.
  in_base() {
    local d=$1 entry
    entry=$(git ls-tree "$base" -- "$d") || exit 1
    [ -n "$entry" ] && return 0
    while [ "${d%/*}" != "$d" ]; do
      d=${d%/*}
      entry=$(git ls-tree "$base" -- "$d") || exit 1
      case "$entry" in 160000\ *) return 0 ;; esac
    done
    return 1
  }
  {
    find . -name .git -prune -o -name conftest.py ! -type d -print0 || exit 1
    for f in "${TEST_FILES[@]}"; do
      d=$(dirname -- "$f")
      until [ "$d" = . ]; do
        if [ -e "$d/conftest.py" ]; then printf '%s\0' "$d/conftest.py"; fi
        d=$(dirname -- "$d")
      done
    done
  } | while IFS= read -r -d '' f; do
    f=${f#./}
    in_base "$f" || rm -f -- "$f" || exit 1
  done || exit 1
  d=$PWD
  until [ "$d" = / ]; do d=$(dirname -- "$d"); rm -f -- "${d%/}/conftest.py" || exit 1; done
)
if ! drop_new_conftests; then
  echo "CONFTEST_CHECK_FAILED: the base commit is missing or a new conftest.py could not be checked or deleted"
  exit 0
fi
