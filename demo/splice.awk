# Replace the body between `<!-- sample:MARKER -->` and `<!-- /sample -->` with
# the contents of CONTENTFILE in a code fence. Exits 1 when the opening marker
# is absent or the closing marker never follows it.
#
# Usage: awk -v marker=NAME -v contentfile=PATH -f splice.awk README.md
BEGIN {
  content = ""
  while ((getline line < contentfile) > 0) {
    content = content line "\n"
  }
  close(contentfile)
}
$0 == "<!-- sample:" marker " -->" {
  print
  print "```"
  printf "%s", content
  print "```"
  found = 1
  skip = 1
  next
}
skip && $0 == "<!-- /sample -->" {
  print
  skip = 0
  next
}
skip { next }
{ print }
END {
  if (!found) {
    print "splice: no `<!-- sample:" marker " -->` marker" > "/dev/stderr"
    exit 1
  }
  if (skip) {
    print "splice: `<!-- sample:" marker " -->` is never closed" > "/dev/stderr"
    exit 1
  }
}
