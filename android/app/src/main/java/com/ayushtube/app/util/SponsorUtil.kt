package com.ayushtube.app.util

import androidx.annotation.CheckResult

object SponsorUtil {
    @CheckResult
    fun getSponsors(): Result<SponsorData> = Result.success(SponsorData())
}
