// Command gomod is the program of the fixture: the CI builds, packs and runs it.
package main

import "fmt"

var version = "dev"

func main() {
	fmt.Println("gomod", version)
}
