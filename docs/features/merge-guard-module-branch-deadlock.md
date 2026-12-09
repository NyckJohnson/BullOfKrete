# Merge guard module-branch deadlock

## Idea

merging the base into a module branch needs a full pass on the base, which can fail on that same module's unfinished coverage; accept the base's after-merge records (or a module-scoped pass) for merges into a module branch

## Discussion notes

## Agreed scope
