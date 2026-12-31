// src/program/embed_main.cpp - bin/basalt-embed: the knowledge archives' embedding worker on the engine's own kernels
// (src/embed/worker.hpp). It reads one JSON command a line on the standard input and answers on the standard output.
#include "embed/worker.hpp"

#include <cstdio>

int main() { return basalt::embed::run_worker(stdin, stdout); }
