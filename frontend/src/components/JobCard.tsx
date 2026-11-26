import { formatPosted, formatSalary, safeUrl, skillList, sourceLabel } from "../format";
import type { Job } from "../types";

const MAX_SKILLS = 8;

export default function JobCard({ job }: { job: Job }) {
  const salary = formatSalary(job.salary);
  const posted = formatPosted(job.posted_at);
  const skills = skillList(job.skills);
  const link = safeUrl(job.job_url);

  return (
    <article className="card">
      <header className="card-head">
        <div>
          <h3>{job.title}</h3>
          <p className="company">{job.company ?? "Company not listed"}</p>
        </div>
        <span className={`badge source-${job.source}`}>{sourceLabel(job.source)}</span>
      </header>

      <ul className="meta">
        <li>{job.location ?? "Location not listed"}</li>
        {posted && <li title={job.posted_at ?? undefined}>Posted {posted}</li>}
        {salary && <li className="salary">{salary}</li>}
      </ul>

      {skills.length > 0 && (
        <ul className="skills" aria-label="Skills">
          {skills.slice(0, MAX_SKILLS).map((skill) => (
            <li key={skill}>{skill}</li>
          ))}
          {skills.length > MAX_SKILLS && <li className="more">+{skills.length - MAX_SKILLS}</li>}
        </ul>
      )}

      {job.description_snippet && <p className="snippet">{job.description_snippet}</p>}

      <footer className="card-foot">
        {link ? (
          <a className="button" href={link} target="_blank" rel="noopener noreferrer">
            View Job
          </a>
        ) : (
          <span className="button disabled" aria-disabled="true">
            No link available
          </span>
        )}
        {job.also_on.length > 0 && (
          <span className="also-on">
            Also on{" "}
            {job.also_on.map((other, i) => {
              const href = safeUrl(other.job_url);
              return (
                <span key={`${other.source}-${i}`}>
                  {i > 0 && ", "}
                  {href ? (
                    <a href={href} target="_blank" rel="noopener noreferrer">
                      {sourceLabel(other.source)}
                    </a>
                  ) : (
                    sourceLabel(other.source)
                  )}
                </span>
              );
            })}
          </span>
        )}
      </footer>
    </article>
  );
}
