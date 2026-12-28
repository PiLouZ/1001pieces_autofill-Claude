"""
Validateur de données pour l'application de gestion d'appareils
"""

import re
from typing import Dict, List, Optional, Any
from dataclasses import dataclass

import sys
import os
sys.path.append(os.path.join(os.path.dirname(__file__), '..', '..'))

from src.core.config import Config

@dataclass
class ValidationResult:
    """Résultat d'une validation"""
    is_valid: bool
    error_message: Optional[str] = None
    warning_message: Optional[str] = None
    suggestions: Optional[List[str]] = None

class DataValidator:
    """Classe de validation des données"""
    
    def __init__(self):
        self.validation_rules = self._initialize_validation_rules()
    
    def _initialize_validation_rules(self) -> Dict[str, Dict[str, Any]]:
        """Initialiser les règles de validation"""
        return {
            'type': {
                'max_length': Config.MAX_FIELD_LENGTH,
                'required': False,
                'regex': None,
                'custom_validator': None
            },
            'manufacturer': {
                'max_length': Config.MAX_FIELD_LENGTH,
                'required': False,
                'regex': None,
                'custom_validator': None
            },
            'ref_modele': {
                'max_length': 100,
                'required': False,
                'regex': None,  # Pas de regex restrictif - géré par custom_validator
                'custom_validator': self._validate_reference_format
            },
            'commercial_ref': {
                'max_length': 100,
                'required': False,
                'regex': None,  # Pas de regex restrictif - géré par custom_validator
                'custom_validator': self._validate_reference_format
            },
            'other_ref': {
                'max_length': 100,
                'required': False,
                'regex': None,  # Pas de regex restrictif - géré par custom_validator
                'custom_validator': self._validate_reference_format
            },
            'category': {
                'max_length': 50,
                'required': False,
                'regex': None,
                'custom_validator': None
            },
            'notes': {
                'max_length': 1000,
                'required': False,
                'regex': None,
                'custom_validator': None
            }
        }
    
    def validate_field(self, field_name: str, value: str, 
                      context: Optional[Dict[str, Any]] = None) -> ValidationResult:
        """Valider un champ spécifique"""
        if field_name not in self.validation_rules:
            return ValidationResult(
                is_valid=False, 
                error_message=f"Champ inconnu: {field_name}"
            )
        
        rules = self.validation_rules[field_name]
        
        # Validation de la longueur
        if value and len(value) > rules['max_length']:
            return ValidationResult(
                is_valid=False,
                error_message=Config.get_validation_error(
                    f"{field_name}_too_long",
                    max_length=rules['max_length']
                )
            )
        
        # Validation du format avec regex
        if value and rules['regex']:
            if not re.match(rules['regex'], value):
                return ValidationResult(
                    is_valid=False,
                    error_message=f"Format invalide pour {field_name}: {value}"
                )
        
        # Validation personnalisée
        if rules['custom_validator']:
            result = rules['custom_validator'](value, context)
            if not result.is_valid:
                return result
        
        return ValidationResult(is_valid=True)
    
    def _validate_reference_format(self, value: str, 
                                  context: Optional[Dict[str, Any]] = None) -> ValidationResult:
        """Validation personnalisée pour les références - TRÈS PERMISSIVE"""
        if not value:
            return ValidationResult(is_valid=True)
        
        # Nettoyer la valeur en supprimant les espaces au début/fin
        cleaned_value = value.strip()
        if not cleaned_value:
            return ValidationResult(is_valid=True)
        
        # Vérifier seulement les caractères vraiment problématiques pour les bases de données/fichiers
        # Autoriser: espaces, parenthèses, barres obliques, plus, deux-points, tirets, points, etc.
        forbidden_chars = ['\0', '\r', '\n', '\t']  # Seulement les caractères de contrôle dangereux
        for char in forbidden_chars:
            if char in cleaned_value:
                return ValidationResult(
                    is_valid=False,
                    error_message="Caractère de contrôle interdit dans la référence"
                )
        
        # Vérifier que ce n'est pas que des espaces ou caractères vides
        if not cleaned_value.strip():
            return ValidationResult(
                is_valid=False,
                error_message="La référence ne peut pas être vide ou contenir seulement des espaces"
            )
        
        # Suggestions d'amélioration (mais n'empêchent pas la validation)
        suggestions = []
        if len(cleaned_value) != len(cleaned_value.strip()):
            suggestions.append("Supprimer les espaces au début/fin de la référence")
        
        if len(cleaned_value) > 50:
            suggestions.append("La référence est très longue, considérer la raccourcir")
        
        return ValidationResult(
            is_valid=True,
            suggestions=suggestions if suggestions else None
        )
