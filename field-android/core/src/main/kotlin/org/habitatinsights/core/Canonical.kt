package org.habitatinsights.core

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import java.math.BigDecimal
import java.math.MathContext
import java.math.RoundingMode
import java.security.MessageDigest

/**
 * RFC 8785 (JCS) canonical JSON and the record hash used by every HABITAT Insights component.
 * Must produce byte-identical output to tools/habitat_contracts/canonical.py; both are checked
 * against contracts/test-vectors/canonical.json.
 */
object Canonical {
    fun canonicalize(element: JsonElement): String = StringBuilder().also { write(element, it) }.toString()

    /** SHA-256 over the canonical JSON of the record without its top-level "hash" member. */
    fun recordHash(record: JsonObject): String =
        "sha256:" + sha256Hex(canonicalize(JsonObject(record - "hash")).toByteArray(Charsets.UTF_8))

    fun fileHash(bytes: ByteArray): String = "sha256:" + sha256Hex(bytes)

    fun sha256Hex(bytes: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }

    private fun write(e: JsonElement, out: StringBuilder) {
        when (e) {
            is JsonNull -> out.append("null")
            is JsonObject -> {
                out.append('{')
                // String.compareTo compares UTF-16 code units, which is the order RFC 8785 requires.
                e.keys.sorted().forEachIndexed { i, key ->
                    if (i > 0) out.append(',')
                    writeString(key, out)
                    out.append(':')
                    write(e.getValue(key), out)
                }
                out.append('}')
            }
            is JsonArray -> {
                out.append('[')
                e.forEachIndexed { i, item ->
                    if (i > 0) out.append(',')
                    write(item, out)
                }
                out.append(']')
            }
            is JsonPrimitive -> when {
                e.isString -> writeString(e.content, out)
                e.booleanOrNull != null -> out.append(e.content)
                else -> out.append(formatNumber(e.content))
            }
        }
    }

    private fun writeString(s: String, out: StringBuilder) {
        out.append('"')
        for (c in s) {
            when (c) {
                '"' -> out.append("\\\"")
                '\\' -> out.append("\\\\")
                '\b' -> out.append("\\b")
                '\u000C' -> out.append("\\f")
                '\n' -> out.append("\\n")
                '\r' -> out.append("\\r")
                '\t' -> out.append("\\t")
                else -> if (c < ' ') out.append("\\u%04x".format(c.code)) else out.append(c)
            }
        }
        out.append('"')
    }

    /** ECMAScript Number::toString of the IEEE 754 double nearest to the JSON number literal. */
    fun formatNumber(literal: String): String {
        val d = literal.toDouble()
        require(d.isFinite()) { "NaN and Infinity are not allowed in canonical JSON" }
        return formatDouble(d)
    }

    /**
     * The shortest decimal that reads back as exactly this double (ECMAScript's choice of digits).
     * Double.toString is not always shortest (it always shows two digits, e.g. 4.9E-324, and older
     * Android runtimes can add digits), so shorter roundings are tried first.
     */
    private fun shortest(value: Double): BigDecimal {
        val full = BigDecimal(value.toString()).stripTrailingZeros()
        for (precision in 1 until full.precision()) {
            val candidate = full.round(MathContext(precision, RoundingMode.HALF_EVEN))
            if (candidate.toDouble() == value) return candidate.stripTrailingZeros()
        }
        return full
    }

    fun formatDouble(value: Double): String {
        if (value == 0.0) return "0"
        val sign = if (value < 0) "-" else ""
        val bd = shortest(Math.abs(value))
        val digits = bd.unscaledValue().toString()
        val k = digits.length
        val n = k - bd.scale() // value = 0.digits x 10^n
        val body = when {
            n in k..21 -> digits + "0".repeat(n - k)
            n in 1..21 -> digits.substring(0, n) + "." + digits.substring(n)
            n in -5..0 -> "0." + "0".repeat(-n) + digits
            else -> {
                val e = n - 1
                val mantissa = if (k == 1) digits else "${digits[0]}." + digits.substring(1)
                mantissa + "e" + (if (e > 0) "+" else "-") + Math.abs(e)
            }
        }
        return sign + body
    }
}
