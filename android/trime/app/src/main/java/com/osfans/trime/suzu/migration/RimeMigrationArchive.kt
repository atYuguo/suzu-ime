package com.osfans.trime.suzu.migration

import android.content.Context
import android.net.Uri
import com.osfans.trime.data.base.DataManager
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

internal object RimeMigrationArchive {
    private val excludedRoots = setOf(
        "build", "llm_token", "ai_status.json", "ai_enabled.state", ".suzu-model-downloads",
        "suzu_sync", "suzu_offline", "sync", "installation.yaml", "user.yaml", ".downloads",
        ".suzu-models", "pleroma", "suzu_ai", "suzu_voice", "identity.key", "peers.tsv",
    )

    fun includes(path: String): Boolean {
        val parts = path.lowercase().split('/')
        if (parts.any { p ->
                p.isEmpty() || p == "." || p == ".." || '\\' in p || p in excludedRoots ||
                    p.startsWith(".suzu-migrate") || p.startsWith("input_log") || p.startsWith("select_") ||
                    p.startsWith("ctx_reset") || p.startsWith("llm_token") || p.contains("_stats") ||
                    p.endsWith(".enabled") || p.endsWith(".log") || p.endsWith(".jsonl") ||
                    p.endsWith(".key") || p.endsWith(".pem") || p.endsWith(".db") || p.endsWith(".tmp") ||
                    p.endsWith(".nv-tmp") || p.contains(".archive.") || p.startsWith("llm_errors.txt") ||
                    p.startsWith("rime_llm_log.txt") || p.startsWith("suzu_ai_log.txt") ||
                    p.endsWith(".part") || p.endsWith(".part.sha256")
            }
        ) return false
        // suzu/index 是由词典生成的索引，换台设备会自己重建；suzu/ 里其余的是用户词
        return parts.take(2) != listOf("suzu", "index")
    }

    fun export(context: Context, uri: Uri) {
        val root = DataManager.userDataDir.canonicalFile
        val output = requireNotNull(context.contentResolver.openOutputStream(uri, "wt"))
        ZipOutputStream(output.buffered()).use { zip ->
            zip.setLevel(1)
            val files = root.walkTopDown().onEnter { dir ->
                dir == root || includes(dir.relativeTo(root).invariantSeparatorsPath) && dir == dir.canonicalFile
            }
            for (file in files) {
                if (!file.isFile || file != file.canonicalFile) continue
                val path = file.relativeTo(root).invariantSeparatorsPath
                if (!includes(path)) continue
                zip.putNextEntry(ZipEntry(path).apply { time = file.lastModified() })
                file.inputStream().use { it.copyTo(zip) }
                zip.closeEntry()
            }
        }
    }
}
