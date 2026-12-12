import { useState } from 'react'
import type { Role } from '../api/types'
import { ROLE_LABEL } from '../api/types'
import { SEVERITY_COLOR } from '../lib/ui'

const ROLE_INTRO: Record<Role, string> = {
  analyst: 'You check whether incidents are real. Open any incident to see which data sources support it, and run the model on new observations.',
  responder: 'You see incidents in the areas assigned to you, worst first. Acknowledge an incident when you are on it and resolve it when it is handled.',
  decision_maker: 'You see a summary of what is happening and what needs a decision. Export a PDF brief to share.',
  admin: 'You check that the system is healthy, manage areas, and can view the app as any role.',
}

const key = (userId: string) => `sf.onboarded.${userId}`

// eslint-disable-next-line react-refresh/only-export-components
export const needsOnboarding = (userId: string) => localStorage.getItem(key(userId)) !== '1'

/** 4-step first-run wizard (T14). Shown once per user; can be reopened from the header. */
export default function Onboarding({ userId, role, onDone }: { userId: string; role: Role; onDone: () => void }) {
  const [step, setStep] = useState(0)
  const finish = () => { localStorage.setItem(key(userId), '1'); onDone() }
  const steps = [
    { title: `Welcome, ${ROLE_LABEL[role]}`, body: <p>{ROLE_INTRO[role]}</p> },
    {
      title: 'Reading the map',
      body: (
        <>
          <p>Blue boxes are areas of interest. Dots are incidents, coloured by severity:</p>
          <ul className="legend">
            {['None', 'Low', 'Moderate', 'High', 'Critical'].map((l, i) => (
              <li key={l}><span className="dot" style={{ background: SEVERITY_COLOR[i] }} />{l}</li>
            ))}
          </ul>
          <p>The dashed ring around a dot is wider when the system is less sure.</p>
        </>
      ),
    },
    {
      title: 'Confidence vs. uncertainty',
      body: (
        <>
          <p><strong>Confidence</strong> is how likely the top answer is. <strong>Uncertainty</strong> says how much to trust that number.</p>
          <ul>
            <li><span className="badge ok">Confident</span>: sources agree.</li>
            <li><span className="badge warn">Some uncertainty</span>: check the evidence first.</li>
            <li><span className="badge bad">Highly uncertain</span>: verify on the ground.</li>
          </ul>
          <p>A <span className="badge mock">MOCK model</span> badge means the result is from a placeholder model, not a trained one.</p>
        </>
      ),
    },
    { title: "You're set", body: <p>Updates arrive live. The ● live marker shows the connection is up.</p> },
  ]
  const s = steps[step]
  return (
    <div className="modal-backdrop">
      <div className="modal" role="dialog" aria-modal="true" aria-labelledby="onb-title">
        <p className="small muted">Step {step + 1} of {steps.length}</p>
        <h2 id="onb-title">{s.title}</h2>
        {s.body}
        <div className="row">
          <button className="link" onClick={finish}>Skip</button>
          <span className="spacer" />
          {step > 0 && <button onClick={() => setStep(step - 1)}>Back</button>}
          {step < steps.length - 1
            ? <button onClick={() => setStep(step + 1)}>Next</button>
            : <button onClick={finish}>Get started</button>}
        </div>
      </div>
    </div>
  )
}
