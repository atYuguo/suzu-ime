// 本地学习记录的追加和原子替换。
#pragma once
#include <string>
#include <vector>

namespace suzu::logic {

bool file_exists(const std::string & path);
// 追加文字；文件打不开返回 false。size_before 给出追加前的文件大小（打不开时为 -1）
bool append_text(const std::string & path, const std::string & text, long long * size_before = nullptr);
long long file_size(const std::string & path);
// 原子替换；失败时保留原文件。
bool replace_file(const std::string & src, const std::string & dst);
// 按行读，去掉行尾的 \n 与 \r（Windows 上旧版本按文本模式追加，记录行是 \r\n 结尾）；文件打不开返回 false
bool read_lines(const std::string & path, std::vector<std::string> & out);
// 撤回刚追加的一条记录：在文件最后 64 行里找最后一个与 line 相同的行，删掉后整体写回（统一写成 \n 结尾）。
// 找不到或写回失败返回 false
bool remove_recent_line(const std::string & path, const std::string & line);
bool replace_text(const std::string & path, const std::string & text);

}  // namespace suzu::logic
