CXX       = g++
CXXSTD    = -std=c++20
WARN      = -Wall -Wextra -Wpedantic -Wshadow
OPT       = -O3 -march=native -flto -DNDEBUG
CXXFLAGS  = $(CXXSTD) $(WARN) $(OPT)
LDFLAGS   = -flto

TARGET    = backtester
SRCS      = main.cpp
HDRS      = $(wildcard src/*.hpp)

all: $(TARGET)

$(TARGET): $(SRCS) $(HDRS)
	$(CXX) $(CXXFLAGS) $(SRCS) -o $(TARGET) $(LDFLAGS)

clean:
	rm -f $(TARGET)