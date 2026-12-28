#pragma once
// Reader for the files of profile/instrument_d4jobs.py.
#include "GaDpSlice.h"
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <string>
#include <vector>
struct SliceHeader { uint64_t eq[4]; gadp::WS seed; int32_t minScore; uint32_t minNode, minOffset; int32_t maxX; uint32_t maxXNode, nodes, seeds, seedstarts; uint64_t columns; };
template <class T> void get(std::ifstream& f, T& v) { f.read((char*)&v, sizeof v); if (!f) { fprintf(stderr, "truncated file\n"); exit(1); } }
template <class T> void get(std::ifstream& f, std::vector<T>& v) { uint64_t n; f.read((char*)&n, 8); if (f) { v.resize(n); f.read((char*)v.data(), n * sizeof(T)); } if (!f) { fprintf(stderr, "truncated file\n"); exit(1); } }
struct GraphData {
	std::vector<uint64_t> bases; std::vector<uint32_t> component, onlyIn, first, out; std::vector<uint8_t> length; uint64_t firstAmbiguous; std::vector<uint64_t> ambiguous;
	explicit GraphData(const std::string& p) { std::ifstream f(p, std::ios::binary); get(f, bases); get(f, component); get(f, onlyIn); get(f, first); get(f, out); get(f, length); get(f, firstAmbiguous); get(f, ambiguous); if (ambiguous.size() != 4 * (length.size() - firstAmbiguous)) { fprintf(stderr, "%s: no ambiguous node table\n", p.c_str()); exit(1); } }
	gadp::Graph view() const { return { bases.data(), component.data(), onlyIn.data(), first.data(), out.data(), length.data(), (uint32_t)firstAmbiguous, ambiguous.data() }; }
};
struct SliceData { SliceHeader h; std::vector<uint32_t> seeds, nodes; std::vector<gadp::Record> records; };
struct JobData {
	int32_t errorCost, xdrop; std::vector<SliceData> slices;
	explicit JobData(const std::string& p)
	{
		std::ifstream f(p, std::ios::binary); uint32_t n; int32_t bandwidth;
		get(f, n); get(f, errorCost); get(f, xdrop); get(f, bandwidth);
		if (bandwidth != gadp::Bandwidth) { fprintf(stderr, "bandwidth %d is not supported\n", bandwidth); exit(1); }
		slices.resize(n);
		for (auto& s : slices) { get(f, s.h); get(f, s.seeds); get(f, s.nodes); get(f, s.records); }
	}
};
