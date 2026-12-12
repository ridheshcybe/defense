export default function LiveDot({ live }: { live: boolean }) {
  return (
    <span className={`live ${live ? 'on' : 'off'}`} title={live ? 'Receiving live updates' : 'Live updates offline; reconnecting'}>
      {live ? '● live' : '○ offline'}
    </span>
  )
}
