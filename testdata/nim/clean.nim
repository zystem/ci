## The fixture of nim-analyzer in the CI of zystem/ci: a program with nothing to find.
proc greet(name: string): string =
  "hello, " & name

when isMainModule:
  echo greet("world")
