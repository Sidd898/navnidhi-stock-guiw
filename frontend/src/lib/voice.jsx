import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'
import { api } from './api'
import { useAuth } from './auth'
import { configureSounds, setSoundMuted } from './sound'
import { canListen, configureVoice, setVoiceMuted } from './speech'

const Ctx = createContext(null)
const muteKey = (u) => `nv.mute.${u}`
const wakeKey = (u) => `nv.wake.${u}`

/** Is this person's browser muted? (read before the provider has loaded — e.g. the sign-in greeting) */
const lsGet = (k) => { try { return window.localStorage.getItem(k) } catch { return null } }
const lsSet = (k, v) => { try { window.localStorage.setItem(k, v) } catch { /* storage blocked */ } }
export const isMutedFor = (username) => !!username && lsGet(muteKey(username)) === '1'

/**
 * Voice & sound settings for the signed-in person: the admin's company-wide settings plus two personal switches
 * kept in this browser — mute (sounds + voice) and "Hey Navnidhi" listening.
 */
export function VoiceProvider({ children }) {
  const { user } = useAuth()
  const who = user?.username || null
  const [data, setData] = useState(null)
  const [muted, setMutedState] = useState(false)
  const [wakeOn, setWakeOnState] = useState(false)
  const [held, setHeld] = useState(false)       // another microphone user (the admin's test window) has the mic

  const reload = useCallback(() => api.voiceSettings().then(setData).catch(() => {}), [])

  useEffect(() => {
    if (!who) { setData(null); return }
    setMutedState(isMutedFor(who))
    setWakeOnState(lsGet(wakeKey(who)) === '1')
    reload()
  }, [who, reload])

  useEffect(() => {
    if (!data) return
    configureSounds(data.settings.sounds)
    configureVoice(data.settings.voice)
  }, [data])
  useEffect(() => { setSoundMuted(muted); setVoiceMuted(muted) }, [muted])

  const setMuted = useCallback((m) => {
    setMutedState(m)
    if (who) lsSet(muteKey(who), m ? '1' : '0')
  }, [who])
  const setWakeOn = useCallback((on) => {
    setWakeOnState(on)
    if (who) lsSet(wakeKey(who), on ? '1' : '0')
  }, [who])

  const value = useMemo(() => ({
    settings: data?.settings || null,
    texts: data?.texts || null,
    aiLang: ['en', 'hi', 'mr'].includes(data?.ai_lang) ? data.ai_lang : 'en',   // set by the admin on the AI brain page
    meta: data ? { events: data.events, themes: data.themes, langs: data.langs, placeholders: data.placeholders } : null,
    muted, setMuted,
    wakeOn, setWakeOn,
    wakeAllowed: canListen() && !!data?.settings?.wake?.enabled && !held,
    hold: setHeld,
    reload,
    apply: (d) => setData((cur) => ({ ...(cur || {}), ...d })),
  }), [data, muted, setMuted, wakeOn, setWakeOn, reload, held])

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}

export const useVoice = () => useContext(Ctx) || {}
