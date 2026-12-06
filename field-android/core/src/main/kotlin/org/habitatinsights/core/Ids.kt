package org.habitatinsights.core

import java.security.SecureRandom
import java.util.UUID

/** Time-ordered UUIDs (RFC 9562 version 7), safe to create offline on any device. */
object Ids {
    private val random = SecureRandom()

    fun uuid7(nowMillis: Long = System.currentTimeMillis()): String {
        val randA = random.nextInt(1 shl 12).toLong()
        val randB = random.nextLong() and 0x3FFF_FFFF_FFFF_FFFFL
        val msb = (nowMillis and 0xFFFF_FFFF_FFFFL shl 16) or (0x7L shl 12) or randA
        val lsb = (0b10L shl 62) or randB
        return UUID(msb, lsb).toString()
    }
}
