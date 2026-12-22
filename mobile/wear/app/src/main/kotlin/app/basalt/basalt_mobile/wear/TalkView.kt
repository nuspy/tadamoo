package app.basalt.basalt_mobile.wear

import android.animation.ValueAnimator
import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.RectF
import android.view.MotionEvent
import android.view.View
import kotlin.math.min
import kotlin.math.sin

/** The round button: its colour and movement say what the conversation is doing; touches are reported as `onPress` and `onRelease`. */
class TalkView(context: Context) : View(context) {
    var onPress: (() -> Unit)? = null
    var onRelease: ((heldMs: Long) -> Unit)? = null

    private val ring = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE }
    private val disc = Paint(Paint.ANTI_ALIAS_FLAG)
    private val glyph = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.WHITE; style = Paint.Style.STROKE; strokeCap = Paint.Cap.ROUND }
    private val glyphFill = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.WHITE }
    private val box = RectF()
    private var down = 0L
    private var t = 0f

    private var phase = "idle"
    private var talking = false
    private var failed = false

    private val clock = ValueAnimator.ofFloat(0f, 1f).apply {
        duration = 1400
        repeatCount = ValueAnimator.INFINITE
        addUpdateListener {
            t = it.animatedFraction
            invalidate()
        }
    }

    init {
        isClickable = true
        contentDescription = context.getString(R.string.tap_to_talk)
    }

    fun show(phase: String, talking: Boolean, failed: Boolean) {
        this.phase = phase
        this.talking = talking
        this.failed = failed
        val moving = talking || phase == "thinking" || phase == "speaking"
        if (moving && !clock.isStarted) clock.start()
        if (!moving && clock.isStarted) {
            clock.cancel()
            t = 0f
        }
        invalidate()
    }

    override fun onDetachedFromWindow() {
        clock.cancel()
        super.onDetachedFromWindow()
    }

    override fun onTouchEvent(e: MotionEvent): Boolean {
        when (e.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                down = e.eventTime
                performHapticFeedback(android.view.HapticFeedbackConstants.CONTEXT_CLICK)
                onPress?.invoke()
            }
            MotionEvent.ACTION_UP -> onRelease?.invoke(e.eventTime - down)
            MotionEvent.ACTION_CANCEL -> onRelease?.invoke(e.eventTime - down)
        }
        return true
    }

    override fun onDraw(c: Canvas) {
        val cx = width / 2f
        val cy = height / 2f
        val r = min(width, height) * 0.42f
        val color = when {
            failed -> Color.rgb(0xd0, 0x6a, 0x2c)
            talking -> Color.rgb(0xd8, 0x3b, 0x3b)
            phase == "thinking" -> Color.rgb(0xe0, 0xa8, 0x2e)
            phase == "speaking" -> Color.rgb(0x2f, 0xa8, 0x6a)
            else -> Color.rgb(0x3a, 0x6e, 0xe8)
        }
        val pulse = if (talking || phase == "speaking") 1f + 0.06f * sin(t * 2f * Math.PI.toFloat()) else 1f
        disc.color = color
        c.drawCircle(cx, cy, r * 0.82f * pulse, disc)
        ring.color = color
        ring.strokeWidth = r * 0.08f
        ring.alpha = 110
        if (phase == "thinking" && !talking) {
            ring.alpha = 255
            box.set(cx - r, cy - r, cx + r, cy + r)
            c.drawArc(box, t * 360f, 100f, false, ring)
        } else {
            c.drawCircle(cx, cy, r, ring)
        }
        drawMic(c, cx, cy, r * 0.82f)
    }

    private fun drawMic(c: Canvas, cx: Float, cy: Float, s: Float) {
        glyph.strokeWidth = s * 0.07f
        val w = s * 0.2f
        box.set(cx - w, cy - s * 0.42f, cx + w, cy + s * 0.08f)
        c.drawRoundRect(box, w, w, glyphFill)
        box.set(cx - s * 0.32f, cy - s * 0.3f, cx + s * 0.32f, cy + s * 0.32f)
        c.drawArc(box, 0f, 180f, false, glyph)
        c.drawLine(cx, cy + s * 0.32f, cx, cy + s * 0.5f, glyph)
        c.drawLine(cx - s * 0.16f, cy + s * 0.5f, cx + s * 0.16f, cy + s * 0.5f, glyph)
    }
}
