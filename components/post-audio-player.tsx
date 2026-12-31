"use client"

import * as React from "react"
import { Loader2, Pause, Play } from "lucide-react"

import { Button } from "@/components/ui/button"

type PostAudioPlayerProps = {
  src: string
  duration: number
}

const SEEK_STEP = 5

function formatTime(seconds: number) {
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`
}

function spokenTime(seconds: number) {
  const minutes = Math.floor(seconds / 60)
  const rest = seconds % 60
  const parts = []
  if (minutes > 0) parts.push(`${minutes} ${minutes === 1 ? "minute" : "minutes"}`)
  if (rest > 0 || minutes === 0) parts.push(`${rest} ${rest === 1 ? "second" : "seconds"}`)
  return parts.join(" ")
}

export function PostAudioPlayer({ src, duration }: PostAudioPlayerProps) {
  const audioRef = React.useRef<HTMLAudioElement>(null)
  // A position the audio element cannot take yet, applied once it has metadata.
  const pendingSeek = React.useRef<number | null>(null)
  const [status, setStatus] = React.useState<"paused" | "loading" | "playing">("paused")
  const [failed, setFailed] = React.useState(false)
  const [position, setPosition] = React.useState(0)

  React.useEffect(() => {
    const audio = audioRef.current
    return () => audio?.pause()
  }, [])

  function fail() {
    const audio = audioRef.current
    if (!audio) return
    pendingSeek.current ??= audio.currentTime
    audio.pause()
    setStatus("paused")
    setFailed(true)
  }

  function toggle() {
    const audio = audioRef.current
    if (!audio) return

    if (status !== "paused") {
      audio.pause()
      setStatus("paused")
      return
    }

    if (failed) {
      setFailed(false)
      audio.load()
    }
    setStatus("loading")
    audio.play().catch((error: unknown) => {
      const name = error instanceof DOMException ? error.name : ""
      if (name === "AbortError") return
      if (name === "NotAllowedError") {
        setStatus("paused")
        return
      }
      fail()
    })
  }

  function seek(seconds: number) {
    const audio = audioRef.current
    if (!audio) return
    const target = Math.min(Math.max(seconds, 0), duration)
    setPosition(target)
    if (failed || audio.readyState < HTMLMediaElement.HAVE_METADATA) {
      pendingSeek.current = target
    } else {
      audio.currentTime = target
    }
  }

  function handleKeyDown(event: React.KeyboardEvent<HTMLInputElement>) {
    if (event.key === "ArrowRight" || event.key === "ArrowUp") {
      event.preventDefault()
      seek(position + SEEK_STEP)
    } else if (event.key === "ArrowLeft" || event.key === "ArrowDown") {
      event.preventDefault()
      seek(position - SEEK_STEP)
    }
  }

  return (
    <section
      aria-label="Listen to this post"
      className="not-prose mt-4 mb-8 flex items-center gap-3 border-y border-white/10 py-3"
    >
      <Button
        type="button"
        size="icon"
        className="h-11 w-11 shrink-0 rounded-full [&_svg]:size-5"
        aria-label={status === "paused" ? "Play audio" : "Pause audio"}
        onClick={toggle}
      >
        {status === "paused" && <Play aria-hidden="true" />}
        {status === "playing" && <Pause aria-hidden="true" />}
        {status === "loading" && (
          <Loader2 aria-hidden="true" className="animate-spin motion-reduce:animate-none" />
        )}
      </Button>
      <div className="min-w-0 flex-1">
        <div className="flex justify-between gap-3 text-sm">
          <span>Listen (AI voice)</span>
          <span className="text-muted-foreground tabular-nums whitespace-nowrap">
            {formatTime(position)} / {formatTime(duration)}
          </span>
        </div>
        <input
          type="range"
          min={0}
          max={duration}
          step={1}
          value={position}
          aria-label="Audio position"
          aria-valuetext={`${spokenTime(position)} of ${spokenTime(duration)}`}
          className="h-11 w-full cursor-pointer accent-primary [color-scheme:dark] ring-offset-background focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2"
          onChange={(event) => seek(Number(event.target.value))}
          onKeyDown={handleKeyDown}
        />
        {failed && (
          <p role="alert" className="text-sm text-foreground">
            Audio could not load. Press play to try again.
          </p>
        )}
      </div>
      <audio
        ref={audioRef}
        src={src}
        preload="none"
        onLoadedMetadata={(event) => {
          if (pendingSeek.current === null) return
          event.currentTarget.currentTime = pendingSeek.current
          pendingSeek.current = null
        }}
        onTimeUpdate={(event) => {
          if (pendingSeek.current !== null) return
          setPosition(Math.min(Math.floor(event.currentTarget.currentTime), duration))
        }}
        onWaiting={(event) => {
          if (!event.currentTarget.paused) setStatus("loading")
        }}
        onPlaying={(event) => {
          if (!event.currentTarget.paused) setStatus("playing")
        }}
        onPause={() => setStatus("paused")}
        onEnded={(event) => {
          event.currentTarget.currentTime = 0
          setPosition(0)
          setStatus("paused")
        }}
        onError={fail}
      />
    </section>
  )
}
