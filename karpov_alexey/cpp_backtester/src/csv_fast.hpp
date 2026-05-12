#pragma once
#include <string>
#include <string_view>
#include <vector>
#include <unordered_map>
#include <cstdint>
#include <stdexcept>
#include <charconv>
#include <limits>
#include <fcntl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

namespace mm::csv {

class Mmap {
public:
    explicit Mmap(const std::string& path) {
        fd_ = ::open(path.c_str(), O_RDONLY);
        if (fd_ < 0) throw std::runtime_error("open failed: " + path);
        struct stat st{};
        if (::fstat(fd_, &st) < 0) { ::close(fd_); throw std::runtime_error("fstat failed"); }
        size_ = static_cast<size_t>(st.st_size);
        if (size_ == 0) { ptr_ = nullptr; return; }
        void* p = ::mmap(nullptr, size_, PROT_READ, MAP_PRIVATE, fd_, 0);
        if (p == MAP_FAILED) { ::close(fd_); throw std::runtime_error("mmap failed"); }
        ptr_ = static_cast<const char*>(p);
        ::madvise(const_cast<char*>(ptr_), size_, MADV_SEQUENTIAL);
    }
    ~Mmap() {
        if (ptr_) ::munmap(const_cast<char*>(ptr_), size_);
        if (fd_ >= 0) ::close(fd_);
    }
    [[nodiscard]] const char* data() const noexcept { return ptr_; }
    [[nodiscard]] size_t      size() const noexcept { return size_; }

private:
    int fd_ = -1;
    const char* ptr_ = nullptr;
    size_t size_ = 0;
};

inline const char* parse_double(const char* p, const char* end, double& out) {
    auto [ptr, ec] = std::from_chars(p, end, out);
    if (ec != std::errc{}) out = std::numeric_limits<double>::quiet_NaN();
    return ptr;
}

inline const char* parse_int64(const char* p, const char* end, int64_t& out) {
    auto [ptr, ec] = std::from_chars(p, end, out);
    if (ec != std::errc{}) out = 0;
    return ptr;
}

inline std::pair<std::unordered_map<std::string,int>, const char*> parse_header(const char* p, const char* end) {
    std::unordered_map<std::string,int> hdr;
    int idx = 0;
    while (p < end && *p != '\n' && *p != '\r') {
        const char* s = p;
        while (p < end && *p != ',' && *p != '\n' && *p != '\r') ++p;
        hdr.emplace(std::string{s, static_cast<size_t>(p - s)}, idx++);
        if (p < end && *p == ',') ++p;
    }
    while (p < end && (*p == '\n' || *p == '\r')) ++p;
    return {hdr, p};
}

} // namespace mm::csv