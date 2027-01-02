// SPDX-FileCopyrightText: 2026 1zumiii
//
// SPDX-License-Identifier: GPL-3.0-or-later

package com.osfans.trime.suzu

import com.osfans.trime.suzu.ReleaseNotes.Block
import java.net.URI

/**
 * 更新说明里的图片与 HTML（ime-227，规则与 Windows 的 ReleaseNotes.cs、macOS 的 ReleaseNotesImages.swift 相同）。
 * 独占一行的 Markdown 图片和整行 HTML 里的 img 标签成为图片块，仅解析为文字说明，
 * 其他地址与加载失败时只留说明文字。其余 HTML 标签一律去掉、不执行。
 */
object ReleaseNotesHtml {
    /** 可以加载的图片域名：发布说明里的图都传在 GitHub 上（附件、仓库文件） */
    private val imageHosts = setOf(
        "github.com",
        "raw.githubusercontent.com",
        "user-images.githubusercontent.com",
        "private-user-images.githubusercontent.com",
    )

    // 只认常见的 HTML 标签名，避免把“<5 ms”之类的正文当成标签
    private const val TAG_NAMES = "p|div|span|img|br|hr|a|picture|source|center|details|summary|sub|sup|b|i|em|strong|kbd|video"
    private val htmlTag = Regex("""</?(?:$TAG_NAMES)\b[^<>]*/?>""", RegexOption.IGNORE_CASE)
    private val imgTag = Regex("""<img\b[^<>]*>""", RegexOption.IGNORE_CASE)
    private val attr = Regex("""\b([a-zA-Z-]+)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+))""")
    private val mdImage = Regex("""^\[?!\[([^\]]*)]\(\s*(\S+?)\s*(?:"[^"]*")?\)(?:]\([^)]*\))?$""")
    private val entity = Regex("""&(#[xX][0-9a-fA-F]+|#[0-9]+|[a-zA-Z]+);""")
    private val named = mapOf("amp" to "&", "lt" to "<", "gt" to ">", "quot" to "\"", "apos" to "'", "nbsp" to "\u00A0")

    /** 整行只有 HTML 标签（如 GitHub 上居中图片用的 <p align="center"><img …></p>） */
    fun isHtmlLine(t: String): Boolean = t.startsWith("<") && htmlTag.replace(t, "").isBlank()

    /** 整行 HTML 里的每个 img 成为图片块，其余标签丢弃 */
    fun imageBlocks(t: String): List<Block> = imgTag.findAll(t).flatMap { imageBlock(imageFromTag(it.value)) }.toList()

    /** 独占一行的 Markdown 图片（也认外面包一层链接的写法）。不是图片行时为 null */
    fun standaloneImage(t: String): List<Block>? {
        val m = mdImage.find(t) ?: return null
        return imageBlock(Block.Image(m.groupValues[2], m.groupValues[1]))
    }

    fun isAllowedImage(url: String): Boolean {
        val uri = runCatching { URI(url) }.getOrNull() ?: return false
        return uri.isAbsolute && uri.scheme.equals("https", ignoreCase = true) && uri.host?.lowercase() in imageHosts
    }

    /** 行内的 HTML 标签：img 换成说明文字，br 换行，其余去掉只留文字 */
    fun stripInline(s: String): String = htmlTag.replace(s) { m ->
        val tag = m.value.lowercase()
        when {
            tag.startsWith("<img") -> imageFromTag(m.value).alt
            tag.startsWith("<br") -> "\n"
            else -> ""
        }
    }

    private fun imageBlock(img: Block.Image): List<Block> = when {
        isAllowedImage(img.url) -> listOf(img)
        img.alt.isNotBlank() -> listOf(Block.Paragraph(img.alt.trim()))
        else -> emptyList()
    }

    /** img 标签的 src、alt 与 width：width 为“75%”时是占可用宽度的百分比，为“395”或“395px”时是像素上限 */
    private fun imageFromTag(tag: String): Block.Image {
        val attrs = mutableMapOf<String, String>()
        for (a in attr.findAll(tag)) {
            val v = a.groups[2]?.value ?: a.groups[3]?.value ?: a.groups[4]?.value ?: ""
            attrs.putIfAbsent(a.groupValues[1].lowercase(), decodeEntities(v))
        }
        var width: Double? = null
        var percent = false
        attrs["width"]?.trim()?.let { w ->
            percent = w.endsWith("%")
            val num = when {
                percent -> w.dropLast(1)
                w.endsWith("px", ignoreCase = true) -> w.dropLast(2)
                else -> w
            }.trim().toDoubleOrNull()
            if (num != null && num > 0) width = if (percent) minOf(num, 100.0) else num else percent = false
        }
        return Block.Image(attrs["src"] ?: "", attrs["alt"] ?: "", width, percent)
    }

    /** HTML 实体解码：命名实体只认常用的几个，数字实体全认 */
    fun decodeEntities(s: String): String = if ('&' !in s) s else entity.replace(s) { m ->
        val body = m.groupValues[1]
        if (body.startsWith("#")) {
            val hex = body.length > 1 && (body[1] == 'x' || body[1] == 'X')
            val code = body.drop(if (hex) 2 else 1).toIntOrNull(if (hex) 16 else 10)
            if (code != null && Character.isValidCodePoint(code)) String(Character.toChars(code)) else m.value
        } else {
            named[body.lowercase()] ?: m.value
        }
    }
}
