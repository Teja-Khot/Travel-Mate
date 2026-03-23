import torch
from transformers import T5Tokenizer, T5ForConditionalGeneration
import os

class ItineraryGenerator:
    """Generate itineraries using trained T5 model"""
    
    def __init__(self, model_path="models/itinerary_model"):
        """Load model and tokenizer"""
        self.device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
        self.model_path = model_path
        
        if not os.path.exists(model_path):
            raise FileNotFoundError(f"Model not found at {model_path}")
        
        self.tokenizer = T5Tokenizer.from_pretrained(model_path)
        self.model = T5ForConditionalGeneration.from_pretrained(model_path)
        self.model = self.model.to(self.device)
        self.model.eval()
        
        print(f"✓ Model loaded on {self.device}")
    
    def generate(self, destination, days, interests):
        """
        Generate itinerary
        
        Args:
            destination (str): City name, e.g., "Goa"
            days (int): Number of days, e.g., 2
            interests (list): List of interests, e.g., ["beaches", "culture"]
        
        Returns:
            str: Generated itinerary text
        """
        # Format input
        interests_str = ", ".join(interests)
        input_text = f"Generate itinerary for {destination}, {days} days, interests: {interests_str}"
        
        # Tokenize
        input_ids = self.tokenizer.encode(
            input_text,
            return_tensors="pt",
            max_length=128,
            truncation=True
        ).to(self.device)
        
        # Generate
        with torch.no_grad():
            output_ids = self.model.generate(
                input_ids,
                max_length=512,
                num_beams=4,
                temperature=0.7,
                top_p=0.9,
                do_sample=True,
                repetition_penalty=2.0
            )
        
        # Decode
        itinerary = self.tokenizer.decode(output_ids[0], skip_special_tokens=True)
        return itinerary


# Example usage
if __name__ == "__main__":
    generator = ItineraryGenerator()
    
    result = generator.generate(
        destination="Agra",
        days=2,
        interests=["monuments", "history"]
    )
    
    print("Generated Itinerary:")
    print(result)
