
import {
    ArrowUpRight,
    Atom,
    BookOpen,
    GitBranch,
    Shield,
    Sparkles,
    Swords,
  } from 'lucide-react'
  
  interface WelcomeScreenProps {
    activeUniverse: 'All' | 'Marvel' | 'DC'
    onSuggestionClick: (question: string) => void
  }
  
  const suggestions = [
    {
      icon: Shield,
      category: 'CHARACTERS',
      question: 'What makes Doctor Strange a Sorcerer Supreme?',
      description: 'Explore powers, origins and abilities',
    },
    {
      icon: GitBranch,
      category: 'STORYLINES',
      question: 'Explain the Marvel multiverse and its branches',
      description: 'Understand timelines and alternate realities',
    },
    {
      icon: Swords,
      category: 'BATTLES',
      question: 'How would Thor compare against Superman?',
      description: 'Compare abilities and feats',
    },
    {
      icon: BookOpen,
      category: 'LORE & HISTORY',
      question: 'What are the origins of the Infinity Stones?',
      description: 'Discover cosmic history and lore',
    },
  ]
  
  function WelcomeScreen({
    activeUniverse,
    onSuggestionClick,
  }: WelcomeScreenProps) {
    return (
      <div className="welcome-screen">
        <div className="welcome-content">
          <div className="welcome-emblem">
            <Atom size={31} strokeWidth={1.4} />
            <span className="emblem-orbit" />
          </div>
  
          <div className="welcome-eyebrow">
            <Sparkles size={13} />
            <span>YOUR MULTIVERSE KNOWLEDGE COMPANION</span>
          </div>
  
          <h1>
            The universe is vast.
            <br />
            <span>Let's explore it.</span>
          </h1>
  
          <p className="welcome-description">
            Dive into the stories, characters, timelines and connections
            that shape the {activeUniverse} universe.
          </p>
  
          <div className="suggestions-heading">
            <span>START EXPLORING</span>
            <span className="suggestions-hint">Choose a path to begin</span>
          </div>
  
          <div className="suggestion-grid">
            {suggestions.map((suggestion) => {
              const Icon = suggestion.icon
  
              return (
                <button
                  className="suggestion-card"
                  key={suggestion.category}
                  onClick={() => onSuggestionClick(suggestion.question)}
                >
                  <div className="suggestion-card-top">
                    <div className="suggestion-icon">
                      <Icon size={18} />
                    </div>
                    <ArrowUpRight size={16} className="suggestion-arrow" />
                  </div>
  
                  <span className="suggestion-category">
                    {suggestion.category}
                  </span>
                  <strong>{suggestion.question}</strong>
                  <span className="suggestion-description">
                    {suggestion.description}
                  </span>
                </button>
              )
            })}
          </div>
  
          <div className="welcome-footer">
            <span className="footer-line" />
            <span>POWERED BY KNOWLEDGE. DRIVEN BY CURIOSITY.</span>
            <span className="footer-line" />
          </div>
        </div>
      </div>
    )
  }
  
  export default WelcomeScreen
  