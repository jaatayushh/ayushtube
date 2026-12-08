package com.ayushtube.app.database.backup

import com.ayushtube.app.database.objects.CommandTemplate
import com.ayushtube.app.database.objects.DownloadedVideoInfo
import com.ayushtube.app.database.objects.OptionShortcut
import kotlinx.serialization.Serializable

@Serializable
data class Backup(
    val templates: List<CommandTemplate>? = null,
    val shortcuts: List<OptionShortcut>? = null,
    val downloadHistory: List<DownloadedVideoInfo>? = null,
)
