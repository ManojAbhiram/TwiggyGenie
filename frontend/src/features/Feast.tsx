// A crop of the photographed meal, with the dish rims as the mask.
export default function Feast() {
  return (
    <svg viewBox="0 0 1000 1250" focusable="false">
      <defs>
        <clipPath id="meal">
          <circle cx="489" cy="630" r="260" />
          <ellipse cx="142" cy="479" rx="102" ry="101" />
          <ellipse cx="277" cy="318" rx="102" ry="96" />
          <ellipse cx="478" cy="269" rx="100" ry="99" />
          <ellipse cx="688" cy="316" rx="102" ry="96" />
          <ellipse cx="836" cy="473" rx="101" ry="100" />
          <circle cx="124" cy="654" r="82" />
          <ellipse cx="869" cy="660" rx="100" ry="101" />
          <circle cx="172" cy="813" r="83" />
          <circle cx="783" cy="836" r="86" />
          <circle cx="309" cy="970" r="80" />
          <circle cx="465" cy="1011" r="111" />
          <circle cx="672" cy="968" r="103" />
        </clipPath>
      </defs>
      <image href="/food/thali.webp" width="1000" height="1250" clipPath="url(#meal)" />
    </svg>
  )
}
